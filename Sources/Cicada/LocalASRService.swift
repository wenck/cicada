import Foundation

/// Keeps the local Qwen3-ASR daemon (`tools/local_asr_service.py` under `uv run`) running
/// while the speech settings point at a local address, and registers this app as an owner. The
/// script's own watchdog exits it once every owner PID is gone, so no quit path of this app — a
/// clean quit, SIGTERM, kill -9 or a crash — can orphan it.
@MainActor final class LocalASRService {
    static let shared = LocalASRService()
    /// The port this app is registered on as an owner; nil when it holds none.
    private var registeredPort: Int?
    /// A newer sync() supersedes answers still coming back for an older one.
    private var generation = 0
    /// The daemon takes seconds to load the model: a sync in that window must not launch another.
    private var launchedAt = Date.distantPast

    private static let uvCandidates = [
        "/opt/homebrew/bin/uv", "/usr/local/bin/uv",
        NSString(string: "~/.local/bin/uv").expandingTildeInPath,
        NSString(string: "~/.cargo/bin/uv").expandingTildeInPath,
    ]
    /// Only for `--required-files`, which imports no model stack: the daemon's own manifest.
    private static let pythonCandidates = [
        "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3",
    ]

    /// The bundled script. scripts/build.sh copies it and the `asr_service/` module directory beside
    /// it; the old ~/.cache single-file copy is not a fallback (it predates the module split and
    /// has no `--required-files`, so it could only fail the check below).
    private var scriptPath: String? {
        Bundle.main.url(forResource: "local_asr_service", withExtension: "py")?.path
    }

    private var uvPath: String? {
        Self.uvCandidates.first(where: { FileManager.default.fileExists(atPath: $0) })
    }

    /// Settings say where hearing goes: the local daemon is wanted only while the hear address is
    /// a port on this Mac.
    func sync(_ c: AIConfig) {
        generation += 1
        let gen = generation
        guard let port = localPort(c) else {
            unregister()
            return
        }
        if let registered = registeredPort, registered != port { unregister() }
        Task {
            // The required-files check runs a process and reads disk: awaited off the MainActor
            // inside this Task, never in sync() itself.
            let verified = await wantedPort(port)
            guard gen == generation else { return }
            guard let port = verified else {
                // The check failed (a transient python failure, a half-copied model). A daemon
                // already registered on this port may still be healthy: tearing it down would make
                // its watchdog exit a working service, so only drop a registration for another port.
                if registeredPort != port { unregister() }
                return
            }
            switch await probe(port) {
            case .ours:
                // A service already up (started by another copy or before this launch): adopt it.
                guard gen == generation, registeredPort != port else { return }
                await ownerRequest("POST", port: port)
                guard gen == generation else { return }
                registeredPort = port
                debugLog("local-asr: adopted the service on port \(port)")
            case .foreign:
                debugLog("local-asr: port \(port) is taken by something else")
            case .none:
                guard gen == generation,
                      !(registeredPort == port && Date().timeIntervalSince(launchedAt) < 30) else { return }
                launch(port: port)
            }
        }
    }

    /// The port the settings ask this Mac to serve on, or nil when hearing goes elsewhere.
    private func localPort(_ c: AIConfig) -> Int? {
        guard let base = c.hearBase, let host = base.host, AIProvider.isLocal(host), let port = base.port
        else { return nil }
        return port
    }

    /// The port of a wanted service, or nil with the reason logged. Fails closed: when the model
    /// cannot be proven complete, the daemon is not launched.
    private func wantedPort(_ port: Int) async -> Int? {
        guard let script = scriptPath else {
            debugLog("local-asr: script not found in the app bundle")
            return nil
        }
        guard uvPath != nil else {
            debugLog("local-asr: uv not found")
            return nil
        }
        // config.json alone is not proof: a half-copied directory would start a daemon that 500s
        // every request. The daemon's own manifest (model_files.py) says where the model lives and
        // which files make it complete, so the app checks the same model the daemon will load.
        // An empty or failed answer is a failure, not "nothing to check".
        guard let manifest = await requiredManifest(script: script) else {
            debugLog("local-asr: model files could not be verified; not launching the daemon")
            return nil
        }
        let missing = manifest.files.filter {
            !FileManager.default.fileExists(atPath: (manifest.dir as NSString).appendingPathComponent($0))
        }
        guard missing.isEmpty else {
            debugLog("local-asr: model incomplete in \(manifest.dir): missing \(missing.joined(separator: ", "))")
            return nil
        }
        return port
    }

    /// What counts as a complete model, asked from the daemon script itself (`--required-files`),
    /// so the directory and the file list exist once. Runs the process off the MainActor, with a
    /// timeout: a hung python must not stall sync() or leak a task per later sync. Returns nil when
    /// the script cannot report a manifest; the caller must then refuse to launch (fail closed).
    private func requiredManifest(script: String) async -> Manifest? {
        guard let python = pythonPath else {
            debugLog("local-asr: no usable python3 for the model check (install Command Line Tools)")
            return nil
        }
        return await Task.detached(priority: .utility) {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            p.arguments = [python, script, "--required-files"]
            // Same reason as launch(): this reads the bundled modules, and bytecode written beside
            // them changes a sealed resource and breaks the app's code signature.
            var env = ProcessInfo.processInfo.environment
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            p.environment = env
            let out = Pipe()
            p.standardOutput = out
            p.standardError = FileHandle.nullDevice
            do {
                try p.run()
            } catch {
                debugLog("local-asr: could not run --required-files: \(error)")
                return nil
            }
            // 2 s is generous for a script that prints three names and exits; a hung interpreter
            // (a broken uv cache, a stalled import) is cut off instead of stalling the launch path.
            let deadline = Date().addingTimeInterval(2)
            while p.isRunning, Date() < deadline { usleep(20_000) }
            if p.isRunning {
                p.terminate()
                usleep(200_000)
                if p.isRunning { kill(p.processIdentifier, SIGKILL) }
                p.waitUntilExit()
                debugLog("local-asr: --required-files timed out after 2 s (\(script))")
                return nil
            }
            let data = out.fileHandleForReading.readDataToEndOfFile()
            guard p.terminationStatus == 0 else {
                debugLog("local-asr: --required-files exited \(p.terminationStatus) (\(script))")
                return nil
            }
            guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let dir = root["dir"] as? String, !dir.isEmpty,
                  let files = root["files"] as? [String], !files.isEmpty else {
                debugLog("local-asr: --required-files reported no manifest (\(script))")
                return nil
            }
            return Manifest(dir: dir, files: files)
        }.value
    }

    /// The daemon's answer to `--required-files`: where the model lives and which files make it
    /// complete. One source for both, so the app and the daemon cannot check different models.
    struct Manifest: Sendable {
        let dir: String
        let files: [String]
    }

    /// The interpreter for `--required-files`, which imports no model stack. Prefer a real
    /// interpreter over /usr/bin/python3: on a Mac without Command Line Tools that path is the
    /// installer stub, which would fail the manifest check and (correctly) stop the daemon from
    /// launching. nil when nothing usable is found, so the gate can fail closed with a clear log.
    private var pythonPath: String? {
        if let found = Self.pythonCandidates.first(where: { FileManager.default.fileExists(atPath: $0) }) {
            return found
        }
        // /usr/bin/python3 only counts when the developer tools it needs are installed.
        let xcode = Process()
        xcode.executableURL = URL(fileURLWithPath: "/usr/bin/xcode-select")
        xcode.arguments = ["-p"]
        xcode.standardOutput = FileHandle.nullDevice
        xcode.standardError = FileHandle.nullDevice
        do {
            try xcode.run()
            xcode.waitUntilExit()
            return xcode.terminationStatus == 0 ? "/usr/bin/python3" : nil
        } catch {
            return nil
        }
    }

    /// What answers on `port`: our service, a foreign one, or nothing.
    private enum Probe { case ours, foreign, none }

    private func probe(_ port: Int) async -> Probe {
        guard let url = URL(string: "http://127.0.0.1:\(port)/health") else { return .none }
        var req = URLRequest(url: url)
        req.timeoutInterval = 1
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard (resp as? HTTPURLResponse) != nil else { return .none }
            let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
            return json?["service"] as? String == "cicada-local-asr" ? .ours : .foreign
        } catch {
            return .none
        }
    }

    /// Transcription stopped: the weights are no longer needed. The process stays, so the next
    /// meeting's first request loads the model again.
    func unload() {
        guard let port = registeredPort else { return }
        Task {
            guard let url = URL(string: "http://127.0.0.1:\(port)/unload") else { return }
            var req = URLRequest(url: url)
            req.httpMethod = "POST"
            req.timeoutInterval = 5
            _ = try? await URLSession.shared.data(for: req)
        }
    }

    private func unregister() {
        guard let port = registeredPort else { return }
        registeredPort = nil
        Task { await ownerRequest("DELETE", port: port) }
    }

    private func ownerRequest(_ method: String, port: Int) async {
        guard let url = URL(string: "http://127.0.0.1:\(port)/owner?pid=\(getpid())") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.timeoutInterval = 2
        _ = try? await URLSession.shared.data(for: req)
    }

    private func launch(port: Int) {
        guard let uv = uvPath, let script = scriptPath else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: uv)
        p.arguments = ["run", script]
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "")
        env["CICADA_ASR_PORT"] = "\(port)"
        env["CICADA_OWNER_PID"] = "\(getpid())"
        // No __pycache__ inside the app: the modules live in Contents/Resources, and writing
        // bytecode there changes a sealed resource, which breaks the code signature of a shipped
        // bundle the first time the daemon runs.
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env

        let logPath = "/tmp/cicada-local-asr.log"
        FileManager.default.createFile(atPath: logPath, contents: nil)
        if let fileHandle = FileHandle(forWritingAtPath: logPath) {
            p.standardOutput = fileHandle
            p.standardError = fileHandle
        } else {
            p.standardOutput = FileHandle.nullDevice
            p.standardError = FileHandle.nullDevice
        }

        do {
            try p.run()
            registeredPort = port
            launchedAt = Date()
            debugLog("local-asr: launched daemon on port \(port) (pid: \(p.processIdentifier))")
        } catch {
            debugLog("local-asr: launch failed: \(error)")
        }
    }
}

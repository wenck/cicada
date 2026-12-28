// Drives the app's real LocalASRService over one settings state and reports what it decided.
//
// Compiled by verify/test_cache_fallback.py together with the unchanged
// Sources/Cicada/LocalASRService.swift and AIProviders.swift, so the decision under test is the
// shipped code's, not a copy. It calls only the class's public API (`sync`), waits for the launch
// it may or may not make, and reports:
//   - whether the daemon was launched (the log line `local-asr: launched daemon on port N`),
//   - which script that launch used (the process's own argv, read before the sandbox stops it),
//   - the reason when it refused (the `local-asr:` log lines).
// The harness always runs this under sandbox-exec with `(deny network-bind)`, so a launch that does
// happen can never take port 8000: the stale script binds a fixed port, and this is what keeps a
// test of it from colliding with the live daemon.

import Foundation

// MARK: - The rest of the app comes from AIProviders.swift, compiled in unchanged

/// The app's localization helper; AIProviders.swift names providers through it.
func L(_ key: String) -> String { key }

var debugLogCapture: [String]? = []
func debugLog(_ message: String) {
    debugLogCapture?.append(message)
}

/// Child processes started by the code under test, read from the process table: the script path a
/// launch used is there even when the sandbox then stops the child from binding.
enum Children {
    static func of(_ pid: pid_t) -> [(pid: pid_t, argv: String)] {
        var out: [(pid_t, String)] = []
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/ps")
        p.arguments = ["-o", "pid=,command=", "-ax"]
        let pipe = Pipe()
        p.standardOutput = pipe
        try? p.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
            let text = line.trimmingCharacters(in: .whitespaces)
            guard let space = text.firstIndex(of: " "), let child = pid_t(text[text.startIndex..<space]) else { continue }
            let argv = String(text[text.index(after: space)...])
            guard isDescendant(child, of: pid) else { continue }
            out.append((child, argv))
        }
        return out
    }

    static func isDescendant(_ child: pid_t, of parent: pid_t) -> Bool {
        var current = child
        for _ in 0..<6 {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/bin/ps")
            p.arguments = ["-o", "ppid=", "-p", String(current)]
            let pipe = Pipe()
            p.standardOutput = pipe
            try? p.run()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            guard let ppid = pid_t(String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)) else {
                return false
            }
            if ppid == parent { return true }
            if ppid <= 1 { return false }
            current = ppid
        }
        return false
    }
}

// MARK: - Driver

@main
struct Driver {
    static func main() async {
        let args = CommandLine.arguments
        guard args.count >= 2, let base = URL(string: args[1]) else {
            FileHandle.standardError.write("usage: LocalASRDriver <hear-base>\n".data(using: .utf8)!)
            exit(2)
        }
        var config = AIConfig(provider: .custom, base: nil, textModel: "", voiceModel: nil,
                              voiceBase: nil, customVoice: nil)
        config.hearModel = "local-asr"
        config.hearBase = base

        LocalASRService.shared.sync(config)
        // The decision involves a child process (--required-files) and possibly a launch. Wait for
        // the log to say one or the other, with a hard ceiling: polling the process table in this
        // loop is both slow and never converges once `uv run` has children of its own.
        let me = getpid()
        var launched = false
        let deadline = Date().addingTimeInterval(20)
        while Date() < deadline {
            try? await Task.sleep(nanoseconds: 100_000_000)
            let lines = debugLogCapture ?? []
            if lines.contains(where: { $0.contains("launched daemon on port") }) { launched = true; break }
            if lines.contains(where: { $0.contains("launch failed") }) { launched = true; break }
            if lines.contains(where: { $0.contains("not launching") || $0.contains("model incomplete")
                                       || $0.contains("script not found") || $0.contains("uv not found")
                                       || $0.contains("could not be verified") }) { break }
        }
        let childArgv = Children.of(me).map(\.argv)

        // Stop anything this driver started: a launched daemon would otherwise keep the sandbox
        // (and the parent's stdout pipe) alive until the caller's timeout.
        var killed: [pid_t] = []
        for (pid, _) in Children.of(me) {
            kill(pid, SIGTERM)
            killed.append(pid)
        }
        if !killed.isEmpty { try? await Task.sleep(nanoseconds: 500_000_000) }
        for pid in killed {
            if kill(pid, 0) == 0 { kill(pid, SIGKILL) }
        }

        let json: [String: Any] = [
            "launched": launched,
            "log": debugLogCapture ?? [],
            "children": childArgv,
            "killed": killed.map { Int($0) },
        ]
        let data = try! JSONSerialization.data(withJSONObject: json, options: [.sortedKeys])
        print(String(decoding: data, as: UTF8.self))
        exit(0)
    }
}

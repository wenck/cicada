import Foundation

/// The AI services the app can use. Ling is the reference (everything works, prompts are tuned on
/// it); the others are OpenAI-compatible and cover text, and some of them voices. Only Ling clones
/// the user's voice and hears audio (Ming), so with any other service speak-back hears on this Mac
/// and translates the text.
///
/// Recommended models come first in every menu and are the defaults: good enough, then cheapest,
/// Chinese first, no reasoning (measured 2026-11: OpenRouter / ZenMux catalogs, Artificial Analysis
/// TTS arena). `inclusionai/ling-*` is Ling itself on the aggregators, so the prompts carry over.
struct AIProvider: Identifiable, Equatable {
    enum Kind: String, CaseIterable, Identifiable {
        case ling, openrouter, zenmux, openai, custom
        var id: String { rawValue }
    }

    struct Model: Equatable {
        let id: String
        /// Why it is recommended, a short UI line.
        let note: String
    }

    let id: Kind
    let name: String
    /// nil for `custom`: the user's address.
    let base: URL?
    /// Where to create a key.
    let site: URL?
    let textModels: [Model]
    /// Empty: this service has no voices here, the room hears the Mac's.
    let voiceModels: [Model]
    /// Voices of `voiceModels` (all Gemini TTS: the same names in every language).
    let voices: [CloudVoice]
    let clones: Bool
    let hearsAudio: Bool
    /// Ling's account allows ~2 requests per second across every model; the aggregators allow far more.
    let spacing: TimeInterval

    var hasVoices: Bool { !voiceModels.isEmpty }

    static let ling = AIProvider(
        id: .ling, name: "Ling", base: URL(string: "https://api.ant-ling.com/v1/"),
        site: URL(string: "https://chat.ant-ling.com/platform/api"),
        textModels: [Model(id: "Ling-3.1-flash", note: L("更准")), Model(id: "Ling-3.0-flash", note: L("更快、更省"))],
        voiceModels: [Model(id: "Ming-3.0-tts-0.5B", note: "")], voices: [],
        clones: true, hearsAudio: true, spacing: 0.6)

    static let gemini: [CloudVoice] = [
        CloudVoice(id: "Kore", gender: L("女")), CloudVoice(id: "Aoede", gender: L("女")),
        CloudVoice(id: "Charon", gender: L("男")), CloudVoice(id: "Puck", gender: L("男")),
    ]

    static let openrouter = AIProvider(
        id: .openrouter, name: "OpenRouter", base: URL(string: "https://openrouter.ai/api/v1/"),
        site: URL(string: "https://openrouter.ai/settings/keys"),
        textModels: [Model(id: "inclusionai/ling-3.1-flash", note: L("和 Ling 同款")),
                     Model(id: "qwen/qwen3.8-flash", note: L("中文好"))],
        voiceModels: [Model(id: "google/gemini-3.8-flash-tts", note: L("效果和价格最均衡")),
                      Model(id: "google/gemini-3.8-flash-lite-tts", note: L("更省"))],
        voices: gemini, clones: false, hearsAudio: false, spacing: 0.1)

    static let zenmux = AIProvider(
        id: .zenmux, name: "ZenMux", base: URL(string: "https://zenmux.ai/api/v1/"),
        site: URL(string: "https://zenmux.ai/settings/keys"),
        textModels: [Model(id: "inclusionai/ling-3.0-flash", note: L("和 Ling 同款")),
                     Model(id: "qwen/qwen3.8-flash", note: L("中文好"))],
        voiceModels: [Model(id: "google/gemini-3.8-flash-tts", note: L("效果和价格最均衡")),
                      Model(id: "google/gemini-3.8-flash-lite-tts", note: L("更省"))],
        voices: gemini, clones: false, hearsAudio: false, spacing: 0.1)

    /// No voices: `/audio/speech` models shut down 2027-01-06 and their successor is Realtime-only.
    static let openai = AIProvider(
        id: .openai, name: "OpenAI", base: URL(string: "https://api.openai.com/v1/"),
        site: URL(string: "https://platform.openai.com/api-keys"),
        textModels: [Model(id: "gpt-5.4-nano", note: L("够用、更省"))],
        voiceModels: [], voices: [], clones: false, hearsAudio: false, spacing: 0.1)

    /// Any OpenAI-compatible address (a company gateway, Ollama, LM Studio…). Voices only when the
    /// user names a speech model; plain standard requests, none of Ling's workarounds.
    static let custom = AIProvider(
        id: .custom, name: L("自定义服务"), base: nil, site: nil,
        textModels: [], voiceModels: [], voices: [], clones: false, hearsAudio: false, spacing: 0.1)

    static let all: [AIProvider] = [.custom, .openai, .openrouter, .zenmux]

    static func named(_ raw: String) -> AIProvider { all.first { $0.id.rawValue == raw } ?? .custom }

    /// http only on this Mac or the local network (Ollama, LM Studio, a GPU box at home or work, a
    /// Tailscale address); anything else must be https.
    static func customBase(_ raw: String) -> URL? {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { return nil }
        if !s.contains("://") { s = (isNearby(s) ? "http://" : "https://") + s }
        if !s.hasSuffix("/") { s += "/" }
        guard let url = URL(string: s), let host = url.host, !host.isEmpty else { return nil }
        if url.scheme == "https" { return url }
        return url.scheme == "http" && isNearby(host) ? url : nil
    }

    /// This Mac: a key isn't needed.
    static func isLocal(_ hostOrURL: String) -> Bool {
        ["localhost", "127.0.0.1", "::1"].contains(host(of: hostOrURL))
    }

    /// This Mac or the local network: plain http is allowed and a key isn't needed. Private IPv4
    /// (10/8, 172.16/12, 192.168/16), link-local, Tailscale's 100.64/10, IPv6 unique and link-local
    /// addresses, and `.local` names.
    static func isNearby(_ hostOrURL: String) -> Bool {
        let h = host(of: hostOrURL).lowercased()
        if isLocal(h) || h.hasSuffix(".local") { return true }
        // Common intranet / internal domain suffixes are nearby without requiring network DNS queries.
        if h.hasSuffix(".srv") || h.hasSuffix(".internal") || h.hasSuffix(".corp")
            || h.hasSuffix(".lan") || h.hasSuffix(".home") || h.hasSuffix(".intra") || h.hasSuffix(".test") {
            return true
        }
        if isPrivateAddress(h) { return true }
        // A name that resolves to a private address is a LAN service too: an internal gateway like
        // `model.example.corp` is reached over plain http even though the name is not an IP.
        // Must contain at least one dot to be a valid domain; avoids blocking main thread while typing single words.
        if !h.contains(":"), h.contains(".") { return resolvesToPrivateAddress(h) }
        return false
    }

    /// Private IPv4 (10/8, 172.16/12, 192.168/16), link-local, Tailscale's 100.64/10, and IPv6
    /// unique and link-local addresses.
    private static func isPrivateAddress(_ h: String) -> Bool {
        let parts = h.split(separator: ".").compactMap { Int($0) }
        if parts.count == 4, h.split(separator: ".").count == 4, parts.allSatisfy({ (0...255).contains($0) }) {
            switch (parts[0], parts[1]) {
            case (10, _), (192, 168), (169, 254): return true
            case (172, 16...31), (100, 64...127): return true
            default: return false
            }
        }
        if h.contains(":") { return h.hasPrefix("fc") || h.hasPrefix("fd") || h.hasPrefix("fe80") }
        return false
    }

    /// Whether `name` resolves to a private address. Cached: the settings screen asks on every
    /// keystroke, and a DNS lookup per keystroke would stall it.
    private static func resolvesToPrivateAddress(_ name: String) -> Bool {
        let key = name.lowercased()
        if let hit = nearbyNames.object(forKey: key as NSString) { return hit.boolValue }
        var hints = addrinfo(ai_flags: 0, ai_family: AF_UNSPEC, ai_socktype: SOCK_STREAM,
                             ai_protocol: 0, ai_addrlen: 0, ai_canonname: nil, ai_addr: nil, ai_next: nil)
        var result: UnsafeMutablePointer<addrinfo>?
        let status = getaddrinfo(key, nil, &hints, &result)
        defer { if result != nil { freeaddrinfo(result) } }
        var nearby = false
        if status == 0, let first = result {
            var node: UnsafeMutablePointer<addrinfo>? = first
            while let current = node {
                if let sa = current.pointee.ai_addr {
                    var buffer = [CChar](repeating: 0, count: Int(NI_MAXHOST))
                    if getnameinfo(sa, current.pointee.ai_addrlen, &buffer, socklen_t(buffer.count),
                                   nil, 0, NI_NUMERICHOST) == 0 {
                        let text = String(cString: buffer)
                        if isPrivateAddress(text) { nearby = true; break }
                    }
                }
                node = current.pointee.ai_next
            }
        }
        nearbyNames.setObject(NSNumber(value: nearby), forKey: key as NSString)
        return nearby
    }

    /// `isNearby`'s answers for names, so the settings screen does not look one up per keystroke.
    private static let nearbyNames = NSCache<NSString, NSNumber>()

    private static func host(of hostOrURL: String) -> String {
        let s = hostOrURL.trimmingCharacters(in: .whitespaces)
        let url = URL(string: s.contains("://") ? s : "http://" + s)
        return (url?.host ?? s).trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
    }
}

/// A built-in voice of a cloud speech model.
struct CloudVoice: Equatable {
    let id: String
    /// "女" / "男", localized.
    let gender: String
}

/// What one call needs to know about the service in use, resolved from settings each time.
struct AIConfig: Equatable {
    var provider: AIProvider
    /// nil: a custom service without a valid address yet.
    var base: URL?
    var textModel: String
    /// nil: no voices with this service (the Mac's speak).
    var voiceModel: String?
    var voiceBase: URL?
    /// The voice a custom speech model speaks with (others pick per language).
    var customVoice: String?
    /// A custom service's speech recognition model (`/audio/transcriptions`) and its address; nil
    /// when recognition stays on this Mac.
    var hearModel: String? = nil
    var hearBase: URL? = nil
    /// A backup recognition model and address when the primary model is rate-limited (429) or fails.
    var hearBackupModel: String? = nil
    var hearBackupBase: URL? = nil
    var hearBackupKey: String? = nil
    /// A custom service's notes (实时纪要, 说话人, files' corrections): another model, and with
    /// 另一个服务 another server with its own key. nil: the same as translation.
    var notesModel: String? = nil
    var notesBase: URL? = nil
    /// 另一个服务 is picked: notes use their own key file when there is one.
    var notesOwnService = false
    /// 另一个服务 with an address that can't be used (http to the internet): notes fail the check.
    var notesBadAddress = false

    var hasVoices: Bool { voiceModel != nil && voiceBase != nil }
    /// The meeting is recognized by the custom service instead of on this Mac.
    var transcribes: Bool { provider.id == .custom && hearModel != nil && hearBase != nil }

    /// Notes go somewhere translation doesn't: they get their own check, result and start gate.
    var notesApart: Bool { provider.id == .custom && (notesModel != nil || notesBase != nil || notesOwnService) }

    /// What a notes call is sent with: notes' model at notes' address, the rest as translation.
    var forNotes: AIConfig {
        guard notesApart else { return self }
        var c = self
        if let notesModel { c.textModel = notesModel }
        if let notesBase { c.base = notesBase }
        return c
    }

    /// Models measured to be unusable for notes on a custom service: they spend the whole output
    /// budget on reasoning and return empty content (mimo-v2.6-pro: 4 of 5 runs, 74-99 s each), or
    /// do not exist on the gateway at all (Ling's names). A stored setting pointing at one of these
    /// is not left to fail every meeting: the notes path uses the measured working model instead,
    /// and says so once in the UI. Translation and speech keep whatever the user chose.
    static let notesKnownBad: Set<String> = [
        "xiaomi/mimo-v2.6-pro", "mimo-v2.6-pro",
        "xiaomi/mimo-v2.7-preview", "mimo-v2.7-preview",
        "Ling-3.1-flash", "Ling-3.0-flash",
        "xiaomi/Ling-3.1-flash", "xiaomi/Ling-3.0-flash",
        "inclusionai/ling-3.1-flash", "inclusionai/ling-3.0-flash",
    ]
    /// The notes model measured to work: valid notes JSON in 6-11 s, no reasoning exhaustion.
    static let notesFallbackModel = "xiaomi/mimo-v2.6-pro-ultraspeed"

    /// True when the stored notes model is one `notesKnownBad` names, so the UI can say the notes
    /// path is running on the fallback rather than the setting the user has.
    var notesModelReplaced: Bool {
        guard provider.id == .custom else { return false }
        let chosen = (notesModel ?? textModel).trimmingCharacters(in: .whitespaces)
        return Self.notesKnownBad.contains(chosen)
    }

    /// The notes call's config with a bad stored model replaced. The replacement is reported, never
    /// silent: `notesModelReplaced` drives one line in the notes window.
    var forNotesWorking: AIConfig {
        var c = forNotes
        guard c.provider.id == .custom, c.notesModelReplaced else { return c }
        c.textModel = Self.notesFallbackModel
        return c
    }

    /// The voices the room can pick from with this service.
    var voices: [CloudVoice] {
        guard hasVoices else { return [] }
        if provider.id == .custom { return customVoice.map { [CloudVoice(id: $0, gender: "")] } ?? [] }
        return provider.voices
    }

    /// The request body, shaped for the service: each one turns thinking off its own way, and
    /// OpenAI's current models take neither `max_tokens` nor a temperature. A custom service gets
    /// `chat_template_kwargs` (vLLM, SGLang and llama.cpp pass it to the chat template, which is
    /// how Qwen3 turns thinking off); `templateKwargs` false leaves it out for a server that
    /// refused it.
    func shape(_ body: inout [String: Any], maxTokens: Int, templateKwargs: Bool = true) {
        switch provider.id {
        case .ling:
            body["max_tokens"] = maxTokens
            body["temperature"] = 0.2
            body["thinking"] = ["type": "disabled"]
        case .openrouter, .zenmux:
            body["max_tokens"] = maxTokens
            body["temperature"] = 0.2
            body["reasoning"] = ["enabled": false]
        case .openai:
            body["max_completion_tokens"] = maxTokens
            body["reasoning_effort"] = "none"
        case .custom:
            body["max_tokens"] = maxTokens
            body["temperature"] = 0.2
            if templateKwargs { body["chat_template_kwargs"] = ["enable_thinking": false] }
        }
    }

    /// The model thought before answering, which makes every translation slow: a `reasoning_content`
    /// (or `reasoning`) field, reasoning tokens in the usage, or a `<think>` block in the answer.
    static func thought(_ root: [String: Any]) -> Bool {
        let message = ((root["choices"] as? [[String: Any]])?.first?["message"]) as? [String: Any]
        for k in ["reasoning_content", "reasoning"] {
            if let r = message?[k] as? String, !r.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return true }
        }
        let details = (root["usage"] as? [String: Any])?["completion_tokens_details"] as? [String: Any]
        if let n = details?["reasoning_tokens"] as? Int, n > 0 { return true }
        return (message?["content"] as? String)?.contains("<think>") ?? false
    }

    /// Text models from a `/models` reply, recommended ones first. Leaves out what cannot chat
    /// (speech, transcription, images, embeddings) when the service says so, or by name for OpenAI.
    static func textModels(fromCatalog data: Data, recommended: [String]) -> [String] {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let list = root["data"] as? [[String: Any]] else { return recommended }
        var ids: [String] = []
        for m in list {
            guard let id = m["id"] as? String, !id.hasSuffix(":batch") else { continue }
            let arch = m["architecture"] as? [String: Any]
            let out = (m["output_modalities"] ?? arch?["output_modalities"]) as? [String]
            if let out, out != ["text"], !out.contains("text") { continue }
            if out == nil, id.range(of: #"(embed|whisper|tts|asr|transcribe|dall-e|image|moderation|realtime|audio|sora|search)"#,
                                    options: .regularExpression) != nil { continue }
            ids.append(id)
        }
        let rest = ids.filter { !recommended.contains($0) }.sorted()
        return recommended + rest
    }
}

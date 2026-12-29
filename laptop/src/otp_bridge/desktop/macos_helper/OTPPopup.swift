// OTPPopup — the macOS popup and clipboard helper of OTP Bridge.
//
// The otp-bridge service starts it and talks to it with one JSON object per line:
//   stdin : {"cmd":"show", "id", "code", "source", "copied", "clear_after", "style",
//            "position", "size", "theme", "monitor", "duration", "preview"}
//           {"cmd":"set_clipboard", "text"}
//           {"cmd":"clear_if", "text", "req"}      -> reply result: true if it cleared
//           {"cmd":"ping", "req"}                  -> reply result: helper version
//   stdout: {"event":"copied","id"}  {"event":"closed","id"}  {"event":"reply","req","result"}
//
// Privacy: a code stays in memory only while its popup is visible (or, while the screen is
// locked, until unlock but at most two minutes). Nothing is logged. Clipboard items are
// marked "concealed" (clipboard managers skip them) and kept on this Mac only (no
// Universal Clipboard to the iPhone).
//
// Build (Xcode Command Line Tools): swiftc -O -o OTPPopup OTPPopup.swift -framework AppKit
// `otp setup` builds it automatically (desktop/macos_setup.py).
//
// NOTE: written on Linux without a Mac to compile it; the first build may need small fixes
// (see docs/macos.md).

import AppKit

let helperVersion = "1"
let concealedType = NSPasteboard.PasteboardType("org.nspasteboard.ConcealedType")
let lockedMaxAge: TimeInterval = 120

func emit(_ object: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: object),
          var line = String(data: data, encoding: .utf8) else { return }
    line += "\n"
    FileHandle.standardOutput.write(line.data(using: .utf8)!)
}

func validCode(_ code: String) -> Bool {
    // A light sanity check only: the service validates codes strictly.
    let allowed = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")
    return (4...16).contains(code.count)
        && code.unicodeScalars.allSatisfy { allowed.contains($0) }
        && code.contains(where: { $0.isASCII && $0.isNumber })
}

func formatCode(_ code: String) -> String {
    guard code.allSatisfy({ $0.isASCII && $0.isNumber }) else { return code }
    if code.count == 6 { return String(code.prefix(3)) + " " + String(code.suffix(3)) }
    if code.count == 8 { return String(code.prefix(4)) + " " + String(code.suffix(4)) }
    return code
}

func screenIsLocked() -> Bool {
    guard let dict = CGSessionCopyCurrentDictionary() as? [String: Any] else { return false }
    return (dict["CGSSessionScreenIsLocked"] as? Bool) ?? false
}

// MARK: - Clipboard

enum Clipboard {
    static func set(_ text: String) {
        let pb = NSPasteboard.general
        _ = pb.prepareForNewContents(with: .currentHostOnly)   // no Universal Clipboard
        pb.setString(text, forType: .string)
        pb.setString("", forType: concealedType)              // clipboard managers skip it
    }

    static func clearIf(_ text: String) -> Bool {
        let pb = NSPasteboard.general
        guard pb.string(forType: .string) == text else { return false }
        pb.clearContents()
        return true
    }
}

// MARK: - Views that react to the first click (the panel never takes keyboard focus)

final class FirstClickButton: NSButton {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

final class ClickableLabel: NSTextField {
    var onClick: (() -> Void)?
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { onClick?() }
}

// MARK: - The popup

final class Popup: NSObject {
    let id: String
    let request: [String: Any]
    var onClosed: ((String) -> Void)?

    private var code: String?
    private let style: String
    private let position: String
    private let monitor: String
    private let factor: CGFloat
    private let clearAfter: TimeInterval
    private let preview: Bool
    private var duration: TimeInterval
    private var elapsed: TimeInterval = 0
    private var clearDeadline: Date?
    private var timer: Timer?
    private var closed = false

    private let panel: NSPanel
    private let statusLabel = NSTextField(labelWithString: "")
    private let copyButton = FirstClickButton(title: "Copy", target: nil, action: nil)

    init(request r: [String: Any], receivedAt: Date) {
        request = r
        id = r["id"] as? String ?? UUID().uuidString
        code = r["code"] as? String ?? ""
        style = r["style"] as? String ?? "card"
        position = r["position"] as? String ?? "top-right"
        monitor = r["monitor"] as? String ?? "active"
        factor = ["small": 0.85, "large": 1.25][r["size"] as? String ?? "normal"] ?? 1.0
        clearAfter = TimeInterval(r["clear_after"] as? Int ?? 45)
        preview = r["preview"] as? Bool ?? false
        duration = TimeInterval(max(3, r["duration"] as? Int ?? 15))
        if (r["copied"] as? Bool) == true {
            clearDeadline = receivedAt.addingTimeInterval(clearAfter)   // counted from arrival
        }
        panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 340, height: 140),
                        styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
        super.init()
        build(theme: r["theme"] as? String ?? "auto", source: r["source"] as? String ?? "")
    }

    private func build(theme: String, source: String) {
        panel.level = .statusBar
        panel.isFloatingPanel = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        if theme == "dark" { panel.appearance = NSAppearance(named: .darkAqua) }
        if theme == "light" { panel.appearance = NSAppearance(named: .aqua) }

        let background = NSVisualEffectView()
        background.material = .hudWindow
        background.blendingMode = .behindWindow
        background.state = .active
        background.wantsLayer = true
        background.layer?.cornerRadius = style == "pill" ? 26 : 18
        background.layer?.masksToBounds = true

        let sourceLabel = NSTextField(labelWithString: source)
        sourceLabel.font = .systemFont(ofSize: 12 * factor, weight: .semibold)
        sourceLabel.textColor = .secondaryLabelColor

        let text = code ?? ""
        let digitsOnly = text.allSatisfy { $0.isASCII && $0.isNumber }
        let codeLabel = ClickableLabel(labelWithString: formatCode(text))
        let codeSize: CGFloat = (style == "bold" ? 42 : style == "pill" ? 20 : 30) * factor
        codeLabel.font = digitsOnly ? .monospacedDigitSystemFont(ofSize: codeSize, weight: .bold)
                                    : .monospacedSystemFont(ofSize: codeSize * 0.92, weight: .bold)
        if style == "bold" { codeLabel.textColor = .controlAccentColor }
        codeLabel.onClick = { [weak self] in self?.copyCode() }

        statusLabel.font = .monospacedDigitSystemFont(ofSize: 11 * factor, weight: .regular)
        statusLabel.textColor = .secondaryLabelColor

        copyButton.target = self
        copyButton.action = #selector(copyCode)
        copyButton.bezelStyle = .rounded
        copyButton.controlSize = .large
        copyButton.keyEquivalent = ""

        let closeButton = FirstClickButton(title: "✕", target: self, action: #selector(closeClicked))
        closeButton.isBordered = false
        closeButton.font = .systemFont(ofSize: 12 * factor)
        closeButton.contentTintColor = .secondaryLabelColor

        let spacer = { () -> NSView in
            let v = NSView()
            v.setContentHuggingPriority(.defaultLow, for: .horizontal)
            return v
        }

        let stack: NSStackView
        if style == "pill" {
            stack = NSStackView(views: [sourceLabel, codeLabel, copyButton, closeButton])
            stack.orientation = .horizontal
            stack.spacing = 12
            stack.edgeInsets = NSEdgeInsets(top: 8, left: 18, bottom: 8, right: 10)
        } else {
            let header = NSStackView(views: [sourceLabel, spacer(), closeButton])
            header.orientation = .horizontal
            var footerViews: [NSView] = [statusLabel, spacer()]
            if style != "minimal" { footerViews.append(copyButton) }
            let footer = NSStackView(views: footerViews)
            footer.orientation = .horizontal
            stack = NSStackView(views: [header, codeLabel, footer])
            stack.orientation = .vertical
            stack.alignment = .leading
            stack.spacing = 8
            stack.edgeInsets = NSEdgeInsets(top: 14, left: 18, bottom: 14, right: 14)
            header.widthAnchor.constraint(equalTo: stack.widthAnchor, constant: -32).isActive = true
            footer.widthAnchor.constraint(equalTo: stack.widthAnchor, constant: -32).isActive = true
            stack.widthAnchor.constraint(equalToConstant: (style == "bold" ? 360 : 340) * factor).isActive = true
        }
        stack.translatesAutoresizingMaskIntoConstraints = false
        background.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: background.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: background.trailingAnchor),
            stack.topAnchor.constraint(equalTo: background.topAnchor),
            stack.bottomAnchor.constraint(equalTo: background.bottomAnchor),
        ])
        panel.contentView = background
        updateStatus()
    }

    func show() {
        guard let content = panel.contentView else { return }
        content.layoutSubtreeIfNeeded()
        let size = content.fittingSize
        panel.setContentSize(size)
        place(size)
        panel.alphaValue = 0
        panel.orderFrontRegardless()
        NSAnimationContext.runAnimationGroup { ctx in
            ctx.duration = 0.2
            panel.animator().alphaValue = 1
        }
        timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in self?.tick() }
    }

    private func place(_ size: NSSize) {
        let mouse = NSEvent.mouseLocation
        let screen = (monitor == "primary" ? NSScreen.screens.first
                      : NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) })
            ?? NSScreen.main ?? NSScreen.screens[0]
        let area = screen.visibleFrame
        let margin: CGFloat = 16
        let parts = position == "center" ? ["center", "center"] : position.split(separator: "-").map(String.init)
        let vertical = parts.first ?? "top"
        let horizontal = parts.count > 1 ? parts[1] : "center"
        var x = area.midX - size.width / 2
        if horizontal == "left" { x = area.minX + margin }
        if horizontal == "right" { x = area.maxX - size.width - margin }
        var y = area.midY - size.height / 2                  // Cocoa: origin at the bottom left
        if vertical == "top" { y = area.maxY - size.height - margin }
        if vertical == "bottom" { y = area.minY + margin }
        panel.setFrameOrigin(NSPoint(x: x, y: y))
    }

    private func tick() {
        if !NSMouseInRect(NSEvent.mouseLocation, panel.frame, false) { elapsed += 0.1 }
        updateStatus()
        if elapsed >= duration { close() }
    }

    private func updateStatus() {
        var text: String
        if preview {
            text = "Preview"
        } else if let deadline = clearDeadline {
            let left = Int(ceil(deadline.timeIntervalSinceNow))
            text = left > 0 ? "Copied · clears in \(left) s" : "Cleared from clipboard"
        } else {
            text = style == "minimal" ? "Click to copy" : "Not copied yet"
        }
        if statusLabel.stringValue != text { statusLabel.stringValue = text }
    }

    @objc func copyCode() {
        guard !closed, let code = code else { return }
        if !preview {
            Clipboard.set(code)
            clearDeadline = Date().addingTimeInterval(clearAfter)
            emit(["event": "copied", "id": id])
        }
        copyButton.title = "Copied"
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.4) { [weak self] in self?.copyButton.title = "Copy" }
        duration = min(duration, elapsed + 1.5)   // fade out soon; hovering keeps it open
    }

    @objc func closeClicked() { close() }

    func close(silently: Bool = false) {
        guard !closed else { return }
        closed = true
        timer?.invalidate()
        timer = nil
        code = nil
        let panel = self.panel
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = 0.15
            panel.animator().alphaValue = 0
        }, completionHandler: { panel.orderOut(nil) })
        if !silently { onClosed?(id) }
    }
}

// MARK: - Commands from the service

final class Controller: NSObject {
    private var popup: Popup?
    private var pending: (request: [String: Any], at: Date)?

    override init() {
        super.init()
        DistributedNotificationCenter.default().addObserver(
            self, selector: #selector(unlocked), name: NSNotification.Name("com.apple.screenIsUnlocked"), object: nil)
    }

    func handle(_ r: [String: Any]) {
        switch r["cmd"] as? String {
        case "show":
            show(r, at: Date())
        case "set_clipboard":
            if let text = r["text"] as? String, text.count <= 64 { Clipboard.set(text) }
        case "clear_if":
            reply(r, Clipboard.clearIf(r["text"] as? String ?? ""))
        case "ping":
            reply(r, helperVersion)
        default:
            break
        }
    }

    private func reply(_ r: [String: Any], _ result: Any) {
        emit(["event": "reply", "req": r["req"] ?? 0, "result": result])
    }

    private func show(_ r: [String: Any], at: Date) {
        guard let code = r["code"] as? String, validCode(code) else { return }
        if screenIsLocked() {   // never on the lock screen: show it after unlocking
            if let old = pending, let oldId = old.request["id"] as? String { emit(["event": "closed", "id": oldId]) }
            pending = (r, at)
            return
        }
        popup?.close()
        let p = Popup(request: r, receivedAt: at)
        p.onClosed = { [weak self] id in
            emit(["event": "closed", "id": id])
            if self?.popup === p { self?.popup = nil }
        }
        popup = p
        p.show()
    }

    @objc private func unlocked() {
        guard let p = pending else { return }
        pending = nil
        if Date().timeIntervalSince(p.at) < lockedMaxAge {
            show(p.request, at: p.at)
        } else if let id = p.request["id"] as? String {
            emit(["event": "closed", "id": id])
        }
    }
}

// MARK: - Main

let app = NSApplication.shared
app.setActivationPolicy(.accessory)   // no Dock icon, never takes focus
let controller = Controller()

DispatchQueue.global(qos: .userInitiated).async {
    while let line = readLine(strippingNewline: true) {
        guard let data = line.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
        DispatchQueue.main.async { controller.handle(object) }
    }
    DispatchQueue.main.async { NSApp.terminate(nil) }   // the service went away
}
app.run()

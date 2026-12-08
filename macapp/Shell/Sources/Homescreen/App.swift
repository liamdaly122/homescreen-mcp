import AppKit
import SwiftUI
import WebKit

@main
struct HomescreenApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var engine = Engine()

    var body: some Scene {
        Window("Homescreen", id: "main") {
            RootView()
                .environmentObject(engine)
                .frame(minWidth: 1000, minHeight: 680)
                .onAppear {
                    delegate.engine = engine
                    if case .starting = engine.state { engine.start() }
                }
        }
        .defaultSize(width: 1360, height: 860)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandGroup(after: .toolbar) {
                Button("Reload") { WebStore.shared.webView?.reload() }
                    .keyboardShortcut("r")
                Button("Restart Engine") { engine.start() }
                    .keyboardShortcut("r", modifiers: [.command, .shift])
            }
            CommandMenu("Device") {
                Button("Open Data Folder") {
                    try? FileManager.default.createDirectory(at: Engine.dataFolder, withIntermediateDirectories: true)
                    NSWorkspace.shared.open(Engine.dataFolder)
                }
                Button("Copy MCP Setup Command") {
                    let cmd = "claude mcp add homescreen -- \"\(Engine.executable.path)\" mcp"
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(cmd, forType: .string)
                }
            }
            CommandGroup(replacing: .help) {
                Button("Homescreen on GitHub") {
                    NSWorkspace.shared.open(URL(string: "https://github.com/kats1123/homescreen-mcp")!)
                }
            }
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    var engine: Engine?

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ notification: Notification) {
        MainActor.assumeIsolated { engine?.stop() }
    }
}

struct RootView: View {
    @EnvironmentObject private var engine: Engine

    var body: some View {
        switch engine.state {
        case .starting:
            VStack(spacing: 14) {
                AppMark().frame(width: 56, height: 56)
                ProgressView().controlSize(.small)
                Text("Starting Homescreen…").foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        case .ready(let url):
            WebView(url: url).ignoresSafeArea()
        case .failed(let message):
            VStack(alignment: .leading, spacing: 12) {
                Text("Homescreen couldn't start").font(.title2.bold())
                ScrollView {
                    Text(message).font(.system(.footnote, design: .monospaced)).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 320)
                Button("Try Again") { engine.start() }.keyboardShortcut(.defaultAction)
            }
            .padding(32)
            .frame(maxWidth: 640, maxHeight: .infinity)
        }
    }
}

/// The four colored squares, as in the web app's logo.
struct AppMark: View {
    var body: some View {
        GeometryReader { g in
            let s = g.size.width, cell = s * 0.4, r = s * 0.1
            ZStack(alignment: .topLeading) {
                ForEach(0..<4) { i in
                    RoundedRectangle(cornerRadius: r)
                        .fill([Color.orange, .green, .blue, .purple][i])
                        .frame(width: cell, height: cell)
                        .offset(x: i % 2 == 0 ? s * 0.07 : s * 0.53, y: i < 2 ? s * 0.07 : s * 0.53)
                }
            }
        }
    }
}

@MainActor
final class WebStore {
    static let shared = WebStore()
    weak var webView: WKWebView?
}

struct WebView: NSViewRepresentable {
    let url: URL

    func makeCoordinator() -> Coordinator { Coordinator(origin: url) }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.allowsMagnification = true
        web.setValue(false, forKey: "drawsBackground")
        web.load(URLRequest(url: url))
        WebStore.shared.webView = web
        return web
    }

    func updateNSView(_ nsView: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        let origin: URL
        init(origin: URL) { self.origin = origin }

        private func isLocal(_ url: URL?) -> Bool {
            url?.host == origin.host && url?.port == origin.port
        }

        // links to anything but the engine open in the default browser
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            if let url = action.request.url, !isLocal(url), url.scheme != "about", url.scheme != "data" {
                NSWorkspace.shared.open(url)
                decisionHandler(.cancel)
            } else {
                decisionHandler(.allow)
            }
        }

        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = action.request.url { NSWorkspace.shared.open(url) }
            return nil
        }

        func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
            let a = NSAlert()
            a.messageText = message
            a.runModal()
            completionHandler()
        }

        func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
            let a = NSAlert()
            a.messageText = message
            a.addButton(withTitle: "OK")
            a.addButton(withTitle: "Cancel")
            completionHandler(a.runModal() == .alertFirstButtonReturn)
        }

        // <input type="file">: used to import a layout file
        func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
            let panel = NSOpenPanel()
            panel.allowsMultipleSelection = parameters.allowsMultipleSelection
            panel.canChooseDirectories = false
            panel.begin { result in completionHandler(result == .OK ? panel.urls : nil) }
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            webView.reload()
        }
    }
}

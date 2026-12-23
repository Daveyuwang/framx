// Run steps on a page in the Mac's own WebKit, the engine of Safari, in a window that nobody sees or hears.
// usage: webkit URL STEPS.js. The steps are the body of an async function. They can press(key), and what they return is printed as JSON.
import AppKit
import WebKit

final class Page: NSObject, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
    let web: WKWebView, window: NSWindow
    let keys: [String: UInt16] = [" ": 49]

    override init() {
        let size = NSSize(width: 1440, height: 860), config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.mediaTypesRequiringUserActionForPlayback = .audio  // as in Safari
        web = WKWebView(frame: NSRect(origin: .zero, size: size), configuration: config)
        window = NSWindow(contentRect: NSRect(origin: NSPoint(x: -20000, y: -20000), size: size), styleMask: .borderless, backing: .buffered, defer: false)
        super.init()
        config.userContentController.addUserScript(WKUserScript(source: """
            const errors = [], press = key => webkit.messageHandlers.press.postMessage(key);
            addEventListener("error", e => errors.push(e.message || "a file failed: " + e.target?.src));
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "press")
        web.navigationDelegate = self
        web.setValue(false, forKey: "windowOcclusionDetectionEnabled")
        let mute = NSSelectorFromString("_setPageMuted:")
        unsafeBitCast(web.method(for: mute), to: (@convention(c) (AnyObject, Selector, UInt) -> Void).self)(web, mute, 1)
        window.contentView = web
        window.orderBack(nil)
        window.makeFirstResponder(web)
        web.load(URLRequest(url: URL(string: CommandLine.arguments[1])!))
    }

    func end(_ words: String, _ code: Int32) {
        print(words)
        exit(code)
    }

    func webView(_ web: WKWebView, didFinish navigation: WKNavigation!) {
        let steps = try! String(contentsOfFile: CommandLine.arguments[2], encoding: .utf8)
        web.callAsyncJavaScript("return JSON.stringify(await (async () => {\(steps)})())", in: nil, in: .page) { result in
            switch result {
            case .success(let value): self.end(value as? String ?? "null", 0)
            case .failure(let error): self.end("\((error as NSError).userInfo)", 1)
            }
        }
    }

    func webView(_ web: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { end("\(error)", 1) }

    // A real key press, which lets the page play sound.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage, replyHandler: @escaping (Any?, String?) -> Void) {
        let key = message.body as! String
        for type in [NSEvent.EventType.keyDown, .keyUp] {
            window.sendEvent(NSEvent.keyEvent(with: type, location: .zero, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                              windowNumber: window.windowNumber, context: nil, characters: key, charactersIgnoringModifiers: key,
                                              isARepeat: false, keyCode: keys[key]!)!)
        }
        replyHandler(nil, nil)
    }
}

NSApplication.shared.setActivationPolicy(.accessory)
let page = Page()
DispatchQueue.main.asyncAfter(deadline: .now() + 90) { page.end("The steps took too long.", 1) }
NSApplication.shared.run()

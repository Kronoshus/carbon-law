import UIKit
import WebKit

// The iOS test shell: one full-screen WKWebView on the Memento Mori web app (the same app as Safari's home-screen
// version). Launch arguments, for the simulator screenshots (ios/sim-screens.sh):
//   -url <address>    the page to open (default: the live app)
//   -token <token>    signs in by putting the session token where the web app keeps it (localStorage aprende_token)
//   -theme <id>       the look (localStorage aprende_theme)
let live = "https://mementomori.carbonlg.com/aprende/"

final class ViewController: UIViewController, WKUIDelegate {
    private var web: WKWebView!

    override func loadView() {
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        // the web app reads this to know it is not in a Safari tab (no "Add to Home Screen" hint)
        config.applicationNameForUserAgent = "Mobile/15E148 Safari/604.1 MementoMori-iOS"
        let args = UserDefaults.standard
        var seed = ""
        if let token = args.string(forKey: "token") { seed += "localStorage.setItem('aprende_token', \(js(token)));" }
        if let theme = args.string(forKey: "theme") { seed += "localStorage.setItem('aprende_theme', \(js(theme)));" }
        if !seed.isEmpty {
            config.userContentController.addUserScript(WKUserScript(source: seed, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        web = WKWebView(frame: .zero, configuration: config)
        web.uiDelegate = self
        web.scrollView.contentInsetAdjustmentBehavior = .never   // the page handles the notch itself (viewport-fit=cover)
        web.isInspectable = true
        view = web
        let address = args.string(forKey: "url") ?? live
        web.load(URLRequest(url: URL(string: address) ?? URL(string: live)!))
    }

    // window.open (Stripe in some flows, external links): open in the same view
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        webView.load(navigationAction.request)
        return nil
    }

    private func js(_ s: String) -> String {
        let data = try! JSONSerialization.data(withJSONObject: [s])
        return String(String(data: data, encoding: .utf8)!.dropFirst().dropLast())
    }
}

final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        window = UIWindow(frame: UIScreen.main.bounds)
        window?.rootViewController = ViewController()
        window?.makeKeyAndVisible()
        return true
    }
}

UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(AppDelegate.self))

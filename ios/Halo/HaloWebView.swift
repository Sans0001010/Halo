import Foundation
import SwiftUI
import WebKit

@MainActor
struct HaloWebView: UIViewRepresentable {
    let endpoint: HaloEndpoint
    let report: @MainActor (String?) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(endpoint: endpoint, report: report)
    }

    func makeUIView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.applicationNameForUserAgent = "HaloTextIOS/1"
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        configuration.mediaTypesRequiringUserActionForPlayback = .all
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.allowsLinkPreview = false
        view.allowsBackForwardNavigationGestures = false
        view.isInspectable = false
        context.coordinator.connect(view)
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {}

    static func dismantleUIView(_ view: WKWebView, coordinator: Coordinator) {
        coordinator.closed = true
        coordinator.preparation?.cancel()
        view.navigationDelegate = nil
        view.uiDelegate = nil
        view.stopLoading()
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        private let endpoint: HaloEndpoint
        private let report: @MainActor (String?) -> Void
        var preparation: Task<Void, Never>?
        var closed = false

        init(endpoint: HaloEndpoint, report: @escaping @MainActor (String?) -> Void) {
            self.endpoint = endpoint
            self.report = report
            super.init()
        }

        func connect(_ webView: WKWebView) {
            preparation = Task { @MainActor [weak self, weak webView] in
                guard let self, let webView else { return }
                do {
                    guard let store = WKContentRuleListStore.default(),
                          let rules = try await store.compileContentRuleList(
                            forIdentifier: "HaloLocalOnly",
                            encodedContentRuleList: try endpoint.rules()
                          ), !Task.isCancelled, !closed else {
                        fail("未能启用访问限制，已取消连接。")
                        return
                    }
                    webView.configuration.userContentController.add(rules)
                    let request = URLRequest(url: endpoint.url, cachePolicy: .reloadIgnoringLocalCacheData,
                                             timeoutInterval: 15)
                    webView.load(request)
                } catch {
                    fail("本机访问规则无法载入，未发起网络请求。")
                }
            }
        }

        private func fail(_ message: String) {
            if !closed { report(message) }
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
            let allowed = !closed && action.targetFrame?.isMainFrame == true
                && action.request.httpMethod == "GET" && !action.shouldPerformDownload
                && endpoint.acceptsNavigation(action.request.url, from: webView.url)
            decisionHandler(allowed ? .allow : .cancel)
        }

        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping @MainActor @Sendable (WKNavigationResponsePolicy) -> Void) {
            guard !closed, response.isForMainFrame, response.canShowMIMEType,
                  let http = response.response as? HTTPURLResponse,
                  http.statusCode == 200, http.mimeType == "text/html",
                  endpoint.acceptsDocument(http.url) else {
                decisionHandler(.cancel)
                fail("电脑未返回有效的 Halo 手机页，请检查托盘显示的地址。")
                return
            }
            decisionHandler(.allow)
        }

        func webView(_ webView: WKWebView,
                     didReceiveServerRedirectForProvisionalNavigation navigation: WKNavigation!) {
            webView.stopLoading()
            fail("入口发生重定向，已中止连接。")
        }

        func webView(_ webView: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                     completionHandler: @escaping @MainActor @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
            let space = challenge.protectionSpace
            let trustedPath = !closed && space.authenticationMethod == NSURLAuthenticationMethodServerTrust
                && space.host == endpoint.address && space.port == endpoint.port
            // No trust override, stored credentials, client certificate or HTTP login.
            completionHandler(trustedPath ? .performDefaultHandling : .cancelAuthenticationChallenge, nil)
        }

        func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                     initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                     decisionHandler: @escaping @MainActor @Sendable (WKPermissionDecision) -> Void) {
            decisionHandler(.deny)
        }

        func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                     initiatedByFrame frame: WKFrameInfo,
                     completionHandler: @escaping @MainActor @Sendable ([URL]?) -> Void) {
            completionHandler(nil)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            if !closed && endpoint.acceptsDocument(webView.url) { report(nil) }
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            fail("手机页加载失败。请核实电脑仍在运行，并从托盘检查连接。")
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            fail("无法建立可信连接。请核对家庭网络、局域网授权、地址和证书指纹。")
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            fail("网页进程已结束。请在电脑上核对播放状态，再手动连接。")
        }
    }
}

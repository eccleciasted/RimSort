"""Qt widget hosting the macOS system WKWebView."""
# pyright: reportAttributeAccessIssue=false

from collections.abc import Callable
from typing import Any, Self

import objc
from Foundation import NSURL, NSObject, NSURLRequest
from PySide6.QtCore import Signal
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QVBoxLayout, QWidget
from WebKit import (
    WKUserScript,
    WKUserScriptInjectionTimeAtDocumentStart,
    WKWebsiteDataStore,
    WKWebView,
    WKWebViewConfiguration,
)

MESSAGE_HANDLER = "rimsort"
_OBSERVED_KEYS = ("estimatedProgress", "URL", "title", "canGoBack", "canGoForward")


class WebKitView(QWidget):
    loadStarted = Signal()
    loadProgress = Signal(int)
    loadFinished = Signal(bool)
    urlChanged = Signal(str)
    titleChanged = Signal(str)
    historyChanged = Signal()
    messageReceived = Signal(dict)

    def __init__(self, user_agent_suffix: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        config = WKWebViewConfiguration.alloc().init()
        config.setWebsiteDataStore_(WKWebsiteDataStore.defaultDataStore())
        config.setApplicationNameForUserAgent_(user_agent_suffix)
        self._delegate = _Delegate.alloc().initWithView_(self)
        self._content = config.userContentController()
        self._content.addScriptMessageHandler_name_(self._delegate, MESSAGE_HANDLER)

        self._wk = WKWebView.alloc().initWithFrame_configuration_(
            ((0, 0), (800, 600)), config
        )
        self._wk.setNavigationDelegate_(self._delegate)
        self._wk.setUIDelegate_(self._delegate)
        for key in _OBSERVED_KEYS:
            self._wk.addObserver_forKeyPath_options_context_(
                self._delegate, key, 0, None
            )

        container = QWidget.createWindowContainer(
            QWindow.fromWinId(objc.pyobjc_id(self._wk)), self
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(container)

    def add_user_script(self, source: str) -> None:
        """Run `source` at document start in every frame of every page."""
        script = WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
            source, WKUserScriptInjectionTimeAtDocumentStart, False
        )
        self._content.addUserScript_(script)

    def load(self, url: str) -> None:
        self._wk.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(url)))

    def url(self) -> str:
        url = self._wk.URL()
        return str(url.absoluteString()) if url is not None else ""

    def title(self) -> str:
        return str(self._wk.title() or "")

    def can_go_back(self) -> bool:
        return bool(self._wk.canGoBack())

    def can_go_forward(self) -> bool:
        return bool(self._wk.canGoForward())

    def back(self) -> None:
        self._wk.goBack()

    def forward(self) -> None:
        self._wk.goForward()

    def reload(self) -> None:
        self._wk.reload()

    def stop(self) -> None:
        self._wk.stopLoading()

    def run_js(
        self, script: str, callback: Callable[[Any], None] | None = None
    ) -> None:
        def handler(result: Any, error: Any) -> None:
            if callback is not None:
                callback(result)

        self._wk.evaluateJavaScript_completionHandler_(script, handler)

    def to_html(self, callback: Callable[[str], None]) -> None:
        self.run_js(
            "document.documentElement.outerHTML",
            lambda html: callback(str(html or "")),
        )

    def dispose(self) -> None:
        """Break the WebKit -> delegate references so both can be freed."""
        self._wk.stopLoading()
        for key in _OBSERVED_KEYS:
            self._wk.removeObserver_forKeyPath_(self._delegate, key)
        self._content.removeScriptMessageHandlerForName_(MESSAGE_HANDLER)
        self._content.removeAllUserScripts()
        self._wk.setNavigationDelegate_(None)
        self._wk.setUIDelegate_(None)


_PROTOCOLS = [
    objc.protocolNamed(name)
    for name in ("WKNavigationDelegate", "WKUIDelegate", "WKScriptMessageHandler")
]


class _Delegate(NSObject, protocols=_PROTOCOLS):  # type: ignore[call-arg]
    def initWithView_(self, view: WebKitView) -> Self:
        delegate = objc.super(_Delegate, self).init()
        delegate.view = view
        return delegate

    def webView_didStartProvisionalNavigation_(self, web_view: Any, nav: Any) -> None:
        self.view.loadStarted.emit()

    def webView_didFinishNavigation_(self, web_view: Any, nav: Any) -> None:
        self.view.loadFinished.emit(True)

    def webView_didFailNavigation_withError_(
        self, web_view: Any, nav: Any, error: Any
    ) -> None:
        self.view.loadFinished.emit(False)

    def webView_didFailProvisionalNavigation_withError_(
        self, web_view: Any, nav: Any, error: Any
    ) -> None:
        self.view.loadFinished.emit(False)

    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(
        self, web_view: Any, config: Any, action: Any, features: Any
    ) -> None:
        # Open target=_blank links in place instead of dropping them
        web_view.loadRequest_(action.request())

    def userContentController_didReceiveScriptMessage_(
        self, controller: Any, message: Any
    ) -> None:
        self.view.messageReceived.emit(dict(message.body()))

    def observeValueForKeyPath_ofObject_change_context_(
        self, key: str, obj: Any, change: Any, context: Any
    ) -> None:
        view = self.view
        if key == "estimatedProgress":
            view.loadProgress.emit(int(obj.estimatedProgress() * 100))
        elif key == "URL":
            view.urlChanged.emit(view.url())
        elif key == "title":
            view.titleChanged.emit(view.title())
        else:
            view.historyChanged.emit()

// Compressor EBAC: app de Mac para reduzir vídeos para o deploy mantendo a qualidade.
//
// O app é uma janela nativa (WebKit) que mostra a tela do Compressor servida pelo motor local
// (motor.py, em http://127.0.0.1:47821). O motor vai dentro do app (Contents/Resources/engine).
// Se um motor já estiver ligado neste Mac (por exemplo o instalado pelo comando do Programs),
// o app usa esse mesmo motor; senão liga o seu e o desliga ao fechar. ffmpeg e yt-dlp vêm do Homebrew.

import AppKit
import WebKit

// Porta do motor. COMPRESSOR_EBAC_PORT existe só para testar o app sem mexer no motor já instalado.
let ENGINE_PORT = Int(ProcessInfo.processInfo.environment["COMPRESSOR_EBAC_PORT"] ?? "") ?? 47821
let ENGINE_BASE = "http://127.0.0.1:\(ENGINE_PORT)"
let SEARCH_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

// MARK: - Textos (pt-BR, es-MX, en)

enum Lang: String { case pt = "pt-BR", es = "es-MX", en = "en" }

let LANG: Lang = {
    let first = (Locale.preferredLanguages.first ?? "pt").lowercased()
    if first.hasPrefix("es") { return .es }
    if first.hasPrefix("en") { return .en }
    return .pt
}()

func tr(_ key: String) -> String {
    let t: [String: [Lang: String]] = [
        "starting": [.pt: "Ligando o motor do Compressor", .es: "Encendiendo el motor del Compresor", .en: "Starting the Compressor engine"],
        "missingTitle": [.pt: "Faltam ferramentas de vídeo neste Mac", .es: "Faltan herramientas de video en esta Mac", .en: "Video tools are missing on this Mac"],
        "missingBody": [.pt: "O Compressor usa o ffmpeg (e o yt-dlp para links do YouTube). Clique em Instalar: o Terminal abre, pede a senha do Mac uma vez e instala tudo (o Homebrew também, se faltar). Leva alguns minutos. Quando terminar, o Compressor abre sozinho.",
                        .es: "El Compresor usa ffmpeg (y yt-dlp para enlaces de YouTube). Haz clic en Instalar: se abre la Terminal, pide la contraseña de la Mac una vez e instala todo (también Homebrew, si falta). Tarda unos minutos. Cuando termine, el Compresor se abre solo.",
                        .en: "The Compressor uses ffmpeg (and yt-dlp for YouTube links). Click Install: Terminal opens, asks for your Mac password once and installs everything (Homebrew too, if missing). It takes a few minutes. When it is done, the Compressor opens on its own."],
        "waiting": [.pt: "Instalando no Terminal. Esta tela continua sozinha quando terminar.", .es: "Instalando en la Terminal. Esta pantalla continúa sola cuando termine.", .en: "Installing in Terminal. This screen moves on by itself when it is done."],
        "shStart": [.pt: "Instalando o que o Compressor EBAC precisa (Homebrew, ffmpeg, yt-dlp e Python).", .es: "Instalando lo que necesita el Compresor EBAC (Homebrew, ffmpeg, yt-dlp y Python).", .en: "Installing what Compressor EBAC needs (Homebrew, ffmpeg, yt-dlp and Python)."],
        "shPassword": [.pt: "Digite a senha do Mac (ela não aparece enquanto você digita) e aperte Enter:", .es: "Escribe la contraseña de la Mac (no se ve mientras escribes) y presiona Enter:", .en: "Type your Mac password (it does not show while you type) and press Enter:"],
        "shNotAdmin": [.pt: "Este usuário não é administrador do Mac, então não pode instalar o Homebrew. Peça ao suporte de TI para instalar o Homebrew, o ffmpeg e o yt-dlp.", .es: "Este usuario no es administrador de la Mac, así que no puede instalar Homebrew. Pide al soporte de TI que instale Homebrew, ffmpeg y yt-dlp.", .en: "This user is not an administrator of the Mac, so it cannot install Homebrew. Ask IT support to install Homebrew, ffmpeg and yt-dlp."],
        "shBrew": [.pt: "Instalando o Homebrew (pode levar alguns minutos; se o Mac pedir as Ferramentas de Linha de Comando, aceite).", .es: "Instalando Homebrew (puede tardar unos minutos; si la Mac pide las Herramientas de Línea de Comandos, acepta).", .en: "Installing Homebrew (it can take a few minutes; if the Mac asks for the Command Line Tools, accept)."],
        "shTools": [.pt: "Instalando ffmpeg, yt-dlp e Python.", .es: "Instalando ffmpeg, yt-dlp y Python.", .en: "Installing ffmpeg, yt-dlp and Python."],
        "shDone": [.pt: "Pronto. Pode fechar esta janela do Terminal: o Compressor EBAC continua sozinho.", .es: "Listo. Puedes cerrar esta ventana de la Terminal: el Compresor EBAC sigue solo.", .en: "Done. You can close this Terminal window: Compressor EBAC moves on by itself."],
        "shFail": [.pt: "Algo deu errado na instalação. Veja as mensagens acima e tente de novo pelo botão Instalar do app.", .es: "Algo salió mal en la instalación. Revisa los mensajes de arriba e inténtalo de nuevo con el botón Instalar de la app.", .en: "Something went wrong with the installation. Check the messages above and try again with the app's Install button."],
        "failTitle": [.pt: "O motor do Compressor não ligou", .es: "El motor del Compresor no encendió", .en: "The Compressor engine did not start"],
        "failBody": [.pt: "Feche outros programas que usem a porta 47821 e tente de novo. Detalhe:", .es: "Cierra otros programas que usen el puerto 47821 e inténtalo de nuevo. Detalle:", .en: "Close other programs using port 47821 and try again. Detail:"],
        "install": [.pt: "Instalar", .es: "Instalar", .en: "Install"],
        "retry": [.pt: "Tentar de novo", .es: "Intentar de nuevo", .en: "Try again"],
        "busyTitle": [.pt: "Há um vídeo sendo comprimido", .es: "Hay un video comprimiéndose", .en: "A video is being compressed"],
        "busyBody": [.pt: "Se fechar o Compressor agora, a compressão é interrompida e o vídeo precisa ir de novo para a fila.",
                     .es: "Si cierras el Compresor ahora, la compresión se interrumpe y el video debe volver a la fila.",
                     .en: "If you quit the Compressor now, the compression stops and the video has to be queued again."],
        "quitAnyway": [.pt: "Fechar mesmo assim", .es: "Cerrar de todos modos", .en: "Quit anyway"],
        "keepOpen": [.pt: "Continuar comprimindo", .es: "Seguir comprimiendo", .en: "Keep compressing"],
        "openFolder": [.pt: "Abrir a pasta dos vídeos", .es: "Abrir la carpeta de los videos", .en: "Open the videos folder"],
        "reload": [.pt: "Recarregar", .es: "Recargar", .en: "Reload"],
        "about": [.pt: "Sobre o Compressor EBAC", .es: "Acerca del Compresor EBAC", .en: "About Compressor EBAC"],
        "hide": [.pt: "Ocultar o Compressor EBAC", .es: "Ocultar Compresor EBAC", .en: "Hide Compressor EBAC"],
        "hideOthers": [.pt: "Ocultar os outros", .es: "Ocultar los demás", .en: "Hide Others"],
        "quit": [.pt: "Sair do Compressor EBAC", .es: "Salir de Compresor EBAC", .en: "Quit Compressor EBAC"],
        "edit": [.pt: "Editar", .es: "Edición", .en: "Edit"],
        "undo": [.pt: "Desfazer", .es: "Deshacer", .en: "Undo"],
        "redo": [.pt: "Refazer", .es: "Rehacer", .en: "Redo"],
        "cut": [.pt: "Recortar", .es: "Cortar", .en: "Cut"],
        "copy": [.pt: "Copiar", .es: "Copiar", .en: "Copy"],
        "paste": [.pt: "Colar", .es: "Pegar", .en: "Paste"],
        "selectAll": [.pt: "Selecionar tudo", .es: "Seleccionar todo", .en: "Select All"],
        "view": [.pt: "Visualizar", .es: "Visualización", .en: "View"],
        "window": [.pt: "Janela", .es: "Ventana", .en: "Window"],
        "minimize": [.pt: "Minimizar", .es: "Minimizar", .en: "Minimize"],
        "close": [.pt: "Fechar janela", .es: "Cerrar ventana", .en: "Close Window"],
    ]
    return t[key]?[LANG] ?? t[key]?[.pt] ?? key
}

// MARK: - Motor

final class Engine {
    private(set) var process: Process?
    let engineDir: URL
    let logURL: URL

    init() {
        engineDir = Bundle.main.resourceURL!.appendingPathComponent("engine")
        let logs = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs")
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        logURL = logs.appendingPathComponent("compressor-ebac-app.log")
    }

    /// Ferramentas embutidas no app (ffmpeg, ffprobe, deno, yt-dlp e Python), montadas por scripts/bundle_deps.py.
    /// São para Apple Silicon; num Mac Intel o app usa as do Homebrew.
    static let depsDir: URL = Bundle.main.resourceURL!.appendingPathComponent("deps")
    static var bundledPython: String { depsDir.appendingPathComponent("python/bin/python3.15").path }
    static var hasBundledTools: Bool {
        #if arch(arm64)
        return FileManager.default.isExecutableFile(atPath: depsDir.appendingPathComponent("bin/ffmpeg").path)
            && FileManager.default.isExecutableFile(atPath: bundledPython)
            && macOSRunsBundledTools
        #else
        return false
        #endif
    }
    /// As ferramentas embutidas vêm das garrafas do Homebrew e só rodam a partir do macOS gravado em deps/MIN_MACOS;
    /// num macOS mais antigo o app usa as do Homebrew do próprio Mac.
    static var macOSRunsBundledTools: Bool {
        let texto = (try? String(contentsOf: depsDir.appendingPathComponent("MIN_MACOS"), encoding: .utf8)) ?? "27.0"
        let partes = texto.trimmingCharacters(in: .whitespacesAndNewlines).split(separator: ".").compactMap { Int($0) }
        let minimo = OperatingSystemVersion(majorVersion: partes.first ?? 27, minorVersion: partes.count > 1 ? partes[1] : 0, patchVersion: 0)
        return ProcessInfo.processInfo.isOperatingSystemAtLeast(minimo)
    }
    /// PATH do motor: primeiro as ferramentas do app, depois as do sistema/Homebrew.
    static var enginePath: String { hasBundledTools ? depsDir.appendingPathComponent("bin").path + ":" + SEARCH_PATH : SEARCH_PATH }

    static func which(_ name: String) -> String? {
        for dir in enginePath.split(separator: ":") {
            let path = "\(dir)/\(name)"
            if FileManager.default.isExecutableFile(atPath: path) { return path }
        }
        return nil
    }

    /// Python que de fato roda (o /usr/bin/python3 sem as Command Line Tools é só um atalho que pede instalação).
    static func python() -> String? {
        let candidatos = (hasBundledTools ? [bundledPython] : []) + ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
        for cand in candidatos where FileManager.default.isExecutableFile(atPath: cand) {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: cand)
            p.arguments = ["-c", "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)"]
            p.standardOutput = FileHandle.nullDevice
            p.standardError = FileHandle.nullDevice
            if (try? p.run()) != nil {
                p.waitUntilExit()
                if p.terminationStatus == 0 { return cand }
            }
        }
        return nil
    }

    /// Lê /v1/status. nil quando ninguém responde (ou não é o motor do Compressor).
    static func status(timeout: TimeInterval = 1.5) -> [String: Any]? {
        guard let url = URL(string: "\(ENGINE_BASE)/v1/status") else { return nil }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: timeout)
        req.httpMethod = "GET"
        let sem = DispatchSemaphore(value: 0)
        var result: [String: Any]?
        URLSession.shared.dataTask(with: req) { data, _, _ in
            if let data, let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any], obj["app"] as? String == "compressor-ebac" {
                result = obj
            }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + timeout + 0.5)
        return result
    }

    enum StartResult { case ready, missingTools(String), failed(String) }

    func start() -> StartResult {
        if Engine.status() != nil { return .ready }  // já tem um motor ligado: usa o mesmo
        guard let py = Engine.python() else { return .missingTools("python") }
        if Engine.which("ffmpeg") == nil || Engine.which("ffprobe") == nil { return .missingTools("ffmpeg") }

        let p = Process()
        p.executableURL = URL(fileURLWithPath: py)
        // -I: ignora PYTHONPATH e pacotes do usuário; -B: não grava __pycache__ dentro do app (quebraria a assinatura)
        p.arguments = ["-I", "-B", engineDir.appendingPathComponent("motor.py").path, "--porta", String(ENGINE_PORT)]
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = Engine.enginePath
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if Engine.hasBundledTools {
            // certificados HTTPS para os downloads (sem Homebrew não há os do OpenSSL dele)
            let certs = Engine.depsDir.appendingPathComponent("python/lib/python3.15/site-packages/certifi/cacert.pem").path
            if FileManager.default.fileExists(atPath: certs) { env["SSL_CERT_FILE"] = certs }
        }
        p.environment = env
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        if let log = try? FileHandle(forWritingTo: logURL) {
            p.standardOutput = log
            p.standardError = log
        }
        do { try p.run() } catch { return .failed(error.localizedDescription) }
        process = p
        for _ in 0..<40 {
            if Engine.status(timeout: 0.5) != nil { return .ready }
            if !p.isRunning { break }
            Thread.sleep(forTimeInterval: 0.25)
        }
        let tail = (try? String(contentsOf: logURL, encoding: .utf8))?.split(separator: "\n").suffix(4).joined(separator: "\n") ?? ""
        stop()
        return .failed(tail.isEmpty ? "port \(ENGINE_PORT)" : tail)
    }

    func stop() {
        guard let p = process, p.isRunning else { process = nil; return }
        p.interrupt()  // SIGINT: o motor cancela o ffmpeg em andamento e sai
        let deadline = Date().addingTimeInterval(3)
        while p.isRunning && Date() < deadline { Thread.sleep(forTimeInterval: 0.1) }
        if p.isRunning { p.terminate() }
        process = nil
    }

    var ownsEngine: Bool { process?.isRunning == true }
}

// MARK: - App

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let engine = Engine()

    func applicationDidFinishLaunching(_ notification: Notification) {
        if ProcessInfo.processInfo.environment["COMPRESSOR_EBAC_PRINT_INSTALLER"] == "1" { runInstaller() }
        buildMenu()
        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "app")
        config.websiteDataStore = .default()
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1120, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Compressor EBAC"
        window.minSize = NSSize(width: 720, height: 560)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("CompressorEBACMain")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        boot()
    }

    func boot() {
        showMessage(title: tr("starting"), body: "", buttons: [], spinner: true)
        DispatchQueue.global(qos: .userInitiated).async {
            let result = self.engine.start()
            DispatchQueue.main.async {
                switch result {
                case .ready:
                    let url = URL(string: "\(ENGINE_BASE)/?lang=\(LANG.rawValue)")!
                    self.web.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
                case .missingTools:
                    self.showMessage(title: tr("missingTitle"), body: tr("missingBody"), buttons: [("install", tr("install")), ("retry", tr("retry"))], spinner: false)
                    self.watchTools()
                case .failed(let detail):
                    self.showMessage(title: tr("failTitle"), body: "\(tr("failBody")) \(detail)", buttons: [("retry", tr("retry"))], spinner: false)
                }
            }
        }
    }

    /// Tela simples do próprio app (ligando, faltam ferramentas, erro), no mesmo visual do EBAC28.
    func showMessage(title: String, body: String, buttons: [(String, String)], spinner: Bool) {
        func esc(_ s: String) -> String {
            s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;").replacingOccurrences(of: ">", with: "&gt;")
        }
        let btns = buttons.enumerated().map { i, b in
            "<button class=\"\(i == 0 ? "b" : "o")\" onclick=\"webkit.messageHandlers.app.postMessage('\(b.0)')\">\(esc(b.1))</button>"
        }.joined()
        let html = """
        <!doctype html><html><head><meta charset="utf-8"><style>
        body{margin:0;font:16px/24px -apple-system,system-ui,sans-serif;background:#f8f7fb;color:#322d40;display:flex;flex-direction:column;min-height:100vh}
        .s{height:4px;background:linear-gradient(90deg,#e76b83 0%,#7484ed 60%,#905db4 100%)}
        .c{flex:1;display:flex;align-items:center;justify-content:center;padding:32px}
        .k{background:#fff;border:1px solid #e3e1ea;border-radius:16px;padding:32px;max-width:560px;display:flex;flex-direction:column;gap:16px}
        h1{margin:0;font-size:22px;line-height:30px;color:#10001f;font-weight:600}
        p{margin:0;white-space:pre-wrap}.r{display:flex;gap:12px}
        button{height:40px;padding:0 18px;border-radius:999px;font:inherit;font-weight:600;cursor:pointer}
        .b{border:0;background:#10001f;color:#fff}.o{border:1px solid #c9c6d3;background:#fff;color:#10001f}
        .sp{width:28px;height:28px;border:3px solid #e3e1ea;border-top-color:#4453c2;border-radius:50%;animation:r 1s linear infinite}
        @keyframes r{to{transform:rotate(360deg)}}
        </style></head><body><div class="s"></div><div class="c"><div class="k">
        \(spinner ? "<div class=\"sp\"></div>" : "")<h1>\(esc(title))</h1>\(body.isEmpty ? "" : "<p>\(esc(body))</p>")<div class="r">\(btns)</div>
        </div></div></body></html>
        """
        web.loadHTMLString(html, baseURL: nil)
    }

    // Botões das telas do app
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        switch message.body as? String {
        case "retry":
            boot()
        case "install":
            runInstaller()
            showMessage(title: tr("missingTitle"), body: tr("waiting"), buttons: [("install", tr("install")), ("retry", tr("retry"))], spinner: true)
            watchTools()
        default:
            break
        }
    }

    /// Escreve um script .command e abre no Terminal: pede a senha uma vez, instala o Homebrew se faltar
    /// (instalador oficial, brew.sh) e depois ffmpeg, yt-dlp e Python.
    func runInstaller() {
        func q(_ s: String) -> String { "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }
        let script = """
        #!/bin/bash
        clear
        echo; echo \(q(tr("shStart"))); echo
        if ! /usr/sbin/dseditgroup -o checkmember -m "$USER" admin >/dev/null 2>&1; then
          echo \(q(tr("shNotAdmin"))); exit 1
        fi
        echo \(q(tr("shPassword")))
        sudo -v || { echo \(q(tr("shFail"))); exit 1; }
        ( while true; do sudo -n true; sleep 50; kill -0 "$$" 2>/dev/null || exit; done ) 2>/dev/null &
        if [ -x /opt/homebrew/bin/brew ]; then BREW=/opt/homebrew/bin/brew
        elif [ -x /usr/local/bin/brew ]; then BREW=/usr/local/bin/brew
        else
          echo; echo \(q(tr("shBrew"))); echo
          NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" || { echo \(q(tr("shFail"))); exit 1; }
          if [ -x /opt/homebrew/bin/brew ]; then BREW=/opt/homebrew/bin/brew; else BREW=/usr/local/bin/brew; fi
        fi
        eval "$("$BREW" shellenv)"
        echo; echo \(q(tr("shTools"))); echo
        "$BREW" install ffmpeg yt-dlp python || { echo \(q(tr("shFail"))); exit 1; }
        echo; echo \(q(tr("shDone"))); echo
        """
        if ProcessInfo.processInfo.environment["COMPRESSOR_EBAC_PRINT_INSTALLER"] == "1" { print(script); exit(0) }  // só para teste
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("Instalar Compressor EBAC.command")
        do {
            try script.write(to: url, atomically: true, encoding: .utf8)
            try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: url.path)
            NSWorkspace.shared.open(url)
        } catch {
            showMessage(title: tr("failTitle"), body: error.localizedDescription, buttons: [("retry", tr("retry"))], spinner: false)
        }
    }

    /// Enquanto faltar ffmpeg ou Python, confere a cada 4 s; quando aparecerem, liga o motor e abre a tela.
    var toolsTimer: Timer?
    func watchTools() {
        toolsTimer?.invalidate()
        toolsTimer = Timer.scheduledTimer(withTimeInterval: 4, repeats: true) { [weak self] timer in
            guard Engine.which("ffmpeg") != nil, Engine.which("ffprobe") != nil, Engine.python() != nil else { return }
            timer.invalidate()
            self?.boot()
        }
    }

    // Só navega dentro do motor local; qualquer outro link abre no navegador padrão.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        let local = url.scheme == "about" || (url.host == "127.0.0.1" && url.port == ENGINE_PORT)
        if local { return decisionHandler(.allow) }
        if action.navigationType == .linkActivated || action.targetFrame == nil { NSWorkspace.shared.open(url) }
        decisionHandler(action.targetFrame?.isMainFrame == false ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    // Se o motor cair (por exemplo o Mac dormiu e ele foi encerrado), tenta religar.
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        boot()
    }

    // MARK: Fechar

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard engine.ownsEngine, let st = Engine.status(timeout: 1), st["busy"] as? Bool == true else { return .terminateNow }
        let alert = NSAlert()
        alert.messageText = tr("busyTitle")
        alert.informativeText = tr("busyBody")
        alert.alertStyle = .warning
        alert.addButton(withTitle: tr("keepOpen"))
        alert.addButton(withTitle: tr("quitAnyway"))
        return alert.runModal() == .alertSecondButtonReturn ? .terminateNow : .terminateCancel
    }

    func applicationWillTerminate(_ notification: Notification) {
        engine.stop()  // só desliga o motor que o próprio app ligou
    }

    // MARK: Menus

    @objc func openFolder() {
        let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Movies/Compressor EBAC/Comprimidos")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        NSWorkspace.shared.open(folder)
    }

    @objc func reload() { boot() }

    func buildMenu() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: tr("about"), action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: tr("hide"), action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        let others = appMenu.addItem(withTitle: tr("hideOthers"), action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        others.keyEquivalentModifierMask = [.command, .option]
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: tr("quit"), action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        main.addItem(appItem)

        let editItem = NSMenuItem()
        let edit = NSMenu(title: tr("edit"))
        edit.addItem(withTitle: tr("undo"), action: Selector(("undo:")), keyEquivalent: "z")
        let redo = edit.addItem(withTitle: tr("redo"), action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: tr("cut"), action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: tr("copy"), action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: tr("paste"), action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: tr("selectAll"), action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        main.addItem(editItem)

        let viewItem = NSMenuItem()
        let view = NSMenu(title: tr("view"))
        view.addItem(withTitle: tr("reload"), action: #selector(reload), keyEquivalent: "r").target = self
        view.addItem(withTitle: tr("openFolder"), action: #selector(openFolder), keyEquivalent: "o").target = self
        viewItem.submenu = view
        main.addItem(viewItem)

        let winItem = NSMenuItem()
        let win = NSMenu(title: tr("window"))
        win.addItem(withTitle: tr("minimize"), action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        win.addItem(withTitle: tr("close"), action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        winItem.submenu = win
        main.addItem(winItem)
        NSApp.windowsMenu = win

        NSApp.mainMenu = main
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()

//! Garage desktop : une fenêtre native (Tauri 2) qui lance le backend Python
//! (`garage-server`, sidecar PyInstaller) sur un port libre, attend qu'il
//! réponde, puis navigue vers http://127.0.0.1:<port>/ où le backend sert
//! l'API et les pages. À la fermeture, le sidecar est arrêté.
//!
//! Variables d'environnement : `GARAGE_DATA` (dossier des données de l'utilisateur, défaut choisi par
//! le serveur), `GARAGE_PORT` (défaut : port libre), `WEBKIT_DISABLE_DMABUF_RENDERER`
//! (forcée à 1 sous Linux si absente : WebKitGTK plante à l'ouverture sous
//! Wayland avec les pilotes NVIDIA, « Error 71 dispatching to Wayland display »).

use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

struct Sidecar(Mutex<Option<CommandChild>>);

fn pick_port() -> u16 {
    if let Ok(v) = std::env::var("GARAGE_PORT") {
        if let Ok(p) = v.parse::<u16>() {
            return p;
        }
    }
    TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .unwrap_or(8070)
}

fn wait_port(port: u16, timeout: Duration) -> bool {
    let addr: SocketAddr = format!("127.0.0.1:{port}").parse().expect("adresse");
    let start = Instant::now();
    while start.elapsed() < timeout {
        if TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    false
}

fn js_escape(s: &str) -> String {
    s.replace('\\', "\\\\")
        .replace('\'', "\\'")
        .replace('\n', "\\n")
}

pub fn run() {
    #[cfg(target_os = "linux")]
    if std::env::var_os("WEBKIT_DISABLE_DMABUF_RENDERER").is_none() {
        std::env::set_var("WEBKIT_DISABLE_DMABUF_RENDERER", "1");
    }
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(Sidecar(Mutex::new(None)))
        .setup(|app| {
            let port = pick_port();
            let window = app.get_webview_window("main").expect("fenêtre principale");

            // GARAGE_PARENT_PID : le sidecar s'arrête seul si cette fenêtre meurt
            // sans passer par RunEvent::Exit (SIGTERM, plantage).
            let cmd = app
                .shell()
                .sidecar("garage-server")?
                .args(["serve", "--port", &port.to_string()])
                .env("GARAGE_PARENT_PID", std::process::id().to_string());
            let (mut rx, child) = cmd.spawn()?;
            *app.state::<Sidecar>().0.lock().expect("verrou sidecar") = Some(child);

            // Journal du backend sur la sortie d'erreur de l'app (utile en debug),
            // dernières lignes gardées pour les afficher si le démarrage échoue.
            let log: std::sync::Arc<Mutex<Vec<String>>> = Default::default();
            let log_rx = log.clone();
            let window_rx = window.clone();
            tauri::async_runtime::spawn(async move {
                while let Some(ev) = rx.recv().await {
                    match ev {
                        CommandEvent::Stdout(l) | CommandEvent::Stderr(l) => {
                            let line = String::from_utf8_lossy(&l).to_string();
                            eprint!("[garage-server] {line}");
                            let mut g = log_rx.lock().expect("verrou log");
                            g.push(line);
                            if g.len() > 40 {
                                g.remove(0);
                            }
                        }
                        CommandEvent::Terminated(t) => {
                            eprintln!("[garage-server] terminé : {t:?}");
                            // the server stopped: say why at once instead of waiting for the port timeout
                            let tail = log_rx.lock().expect("verrou log").join("");
                            let msg = format!("Le serveur s'est arrêté.\\n\\n{}", js_escape(&tail));
                            let _ = window_rx.eval(&format!("window.garageFailed && window.garageFailed('{msg}')"));
                        }
                        _ => {}
                    }
                }
            });

            std::thread::spawn(move || {
                if wait_port(port, Duration::from_secs(90)) {
                    let url = url::Url::parse(&format!("http://127.0.0.1:{port}/")).expect("url");
                    if let Err(e) = window.navigate(url) {
                        eprintln!("navigation impossible : {e}");
                    }
                } else {
                    let tail = log.lock().expect("verrou log").join("");
                    let msg = format!(
                        "Le serveur du garage n'a pas démarré sur le port {port}.\\n\\n{}",
                        js_escape(&tail)
                    );
                    let _ = window.eval(&format!(
                        "window.garageFailed && window.garageFailed('{msg}')"
                    ));
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("construction de l'application garage")
        .run(|app, event| match event {
            // one window only: closing it quits the app (macOS would otherwise keep it running in the Dock)
            RunEvent::WindowEvent {
                event: tauri::WindowEvent::Destroyed,
                ..
            } => app.exit(0),
            RunEvent::Exit => {
                if let Some(child) = app
                    .state::<Sidecar>()
                    .0
                    .lock()
                    .expect("verrou sidecar")
                    .take()
                {
                    let _ = child.kill();
                }
            }
            _ => {}
        });
}

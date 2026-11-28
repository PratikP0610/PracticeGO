use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

static BACKEND_CHILD_PID: AtomicI32 = AtomicI32::new(0);

extern "C" fn handle_posix_termination(sig: libc::c_int) {
    let pid = BACKEND_CHILD_PID.load(Ordering::SeqCst);
    if pid > 0 {
        unsafe {
            // Signal both process group (-pid) and direct PID to guarantee all children terminate
            libc::kill(-pid, libc::SIGTERM);
            libc::kill(pid, libc::SIGTERM);
        }
    }
    unsafe {
        libc::_exit(128 + sig);
    }
}

#[derive(Clone)]
pub struct BackendProcess {
    child: Arc<Mutex<Option<std::process::Child>>>,
}

fn check_backend_health() -> bool {
    use std::io::{Read, Write};
    use std::net::TcpStream;

    let addr = "127.0.0.1:8000";
    if let Ok(mut stream) = TcpStream::connect_timeout(&addr.parse().unwrap(), Duration::from_millis(500)) {
        let _ = stream.set_read_timeout(Some(Duration::from_millis(1000)));
        let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
        let req = b"GET /api/v1/health HTTP/1.1\r\nHost: 127.0.0.1:8000\r\nConnection: close\r\n\r\n";
        if stream.write_all(req).is_ok() {
            let mut buf = [0u8; 1024];
            if let Ok(n) = stream.read(&mut buf) {
                let resp = String::from_utf8_lossy(&buf[..n]);
                return resp.contains("200 OK") || resp.contains("\"status\":\"healthy\"");
            }
        }
    }
    false
}

fn find_backend_binary() -> Option<PathBuf> {
    if let Ok(env_path) = std::env::var("PRACTICEGO_BACKEND_BIN") {
        let p = PathBuf::from(env_path);
        if p.exists() {
            return Some(p);
        }
    }

    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let candidate = dir.join("practicego-backend");
            if candidate.exists() {
                return Some(candidate);
            }
            let candidate = dir.join("practicego-backend-aarch64-apple-darwin");
            if candidate.exists() {
                return Some(candidate);
            }
        }
    }

    let candidates = [
        "binaries/practicego-backend-aarch64-apple-darwin",
        "src-tauri/binaries/practicego-backend-aarch64-apple-darwin",
        "apps/desktop/src-tauri/binaries/practicego-backend-aarch64-apple-darwin",
        "dist/practicego-backend",
        "../../dist/practicego-backend",
    ];

    for c in &candidates {
        let p = PathBuf::from(c);
        if p.exists() {
            return Some(p.canonicalize().unwrap_or(p));
        }
    }

    None
}

#[tauri::command]
fn get_session_token() -> Result<String, String> {
    let token_path = if let Ok(data_dir) = std::env::var("PRACTICEGO_DATA_DIR") {
        PathBuf::from(data_dir).join(".session_token")
    } else {
        let home = std::env::var("HOME").map_err(|e| e.to_string())?;
        PathBuf::from(home).join("Library/Application Support/PracticeGO/.session_token")
    };

    // Poll for up to 10 seconds if backend is still initializing
    for _ in 0..40 {
        if token_path.exists() {
            if let Ok(content) = std::fs::read_to_string(&token_path) {
                let trimmed = content.trim().to_string();
                if !trimmed.is_empty() {
                    return Ok(trimmed);
                }
            }
        }
        std::thread::sleep(Duration::from_millis(250));
    }

    if token_path.exists() {
        std::fs::read_to_string(&token_path)
            .map(|s| s.trim().to_string())
            .map_err(|e| e.to_string())
    } else {
        Err(format!("Session token not found at {:?}", token_path))
    }
}

#[tauri::command]
fn get_backend_status() -> Result<serde_json::Value, String> {
    let is_alive = check_backend_health();
    Ok(serde_json::json!({
        "alive": is_alive,
        "url": "http://127.0.0.1:8000/api/v1"
    }))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let backend_proc = BackendProcess {
        child: Arc::new(Mutex::new(None)),
    };
    let backend_proc_window = backend_proc.clone();
    let backend_proc_cleanup = backend_proc.clone();

    tauri::Builder::default()
        .manage(backend_proc.clone())
        .plugin(
            tauri_plugin_log::Builder::default()
                .level(log::LevelFilter::Info)
                .build(),
        )
        .invoke_handler(tauri::generate_handler![get_session_token, get_backend_status])
        .on_window_event(move |_window, event| {
            if let tauri::WindowEvent::CloseRequested { .. } | tauri::WindowEvent::Destroyed = event {
                if let Ok(mut lock) = backend_proc_window.child.lock() {
                    if let Some(mut child) = lock.take() {
                        let pid = child.id() as i32;
                        log::info!("Window event: terminating backend process (PID/PGID: {})...", pid);
                        unsafe {
                            libc::kill(-pid, libc::SIGTERM);
                            libc::kill(pid, libc::SIGTERM);
                        }
                        let _ = child.wait();
                    }
                }
            }
        })
        .setup(move |_app| {
            if check_backend_health() {
                log::info!("Backend server is already responding healthy on 127.0.0.1:8000");
            } else if let Some(bin_path) = find_backend_binary() {
                log::info!("Spawning backend process from: {:?}", bin_path);
                match std::process::Command::new(&bin_path)
                    .arg("--host")
                    .arg("127.0.0.1")
                    .arg("--port")
                    .arg("8000")
                    .stdin(std::process::Stdio::null())
                    .process_group(0) // Establish dedicated process group for clean tree reaping
                    .spawn()
                {
                    Ok(child) => {
                        let pid = child.id() as i32;
                        log::info!("Backend spawned successfully with PID and PGID {}", pid);
                        BACKEND_CHILD_PID.store(pid, Ordering::SeqCst);
                        unsafe {
                            libc::signal(libc::SIGTERM, handle_posix_termination as *const () as usize);
                            libc::signal(libc::SIGINT, handle_posix_termination as *const () as usize);
                        }

                        if let Ok(mut lock) = backend_proc.child.lock() {
                            *lock = Some(child);
                        }

                        // Await backend readiness up to 15 seconds
                        let start = std::time::Instant::now();
                        let mut healthy = false;
                        while start.elapsed() < Duration::from_secs(15) {
                            if check_backend_health() {
                                healthy = true;
                                break;
                            }
                            std::thread::sleep(Duration::from_millis(250));
                        }

                        if healthy {
                            log::info!("Backend ready and responding healthy in {:?}", start.elapsed());
                        } else {
                            log::warn!("Backend spawned (PID {}) but health check timed out after 15s", pid);
                        }
                    }
                    Err(e) => {
                        log::error!("Failed to spawn backend process: {}", e);
                    }
                }
            } else {
                log::warn!("No backend binary found in search paths. Assuming standalone server or development mock.");
            }

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(move |_app_handle, event| {
            if let tauri::RunEvent::ExitRequested { .. } | tauri::RunEvent::Exit = event {
                if let Ok(mut lock) = backend_proc_cleanup.child.lock() {
                    if let Some(mut child) = lock.take() {
                        let pid = child.id() as i32;
                        log::info!("App exit: cleaning up backend process (PID/PGID: {})...", pid);
                        unsafe {
                            libc::kill(-pid, libc::SIGTERM);
                            libc::kill(pid, libc::SIGTERM);
                        }
                        let _ = child.wait();
                    }
                }
            }
        });
}

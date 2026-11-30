use doomed_egg::{
    framebuffer_to_rgba_bytes, load_degg_into_egraph, DrawCommand, SyscallHost, SCREEN_HEIGHT,
    SCREEN_PIXELS, SCREEN_WIDTH,
};
use egglog::EGraph;
use iced::{
    event, executor, keyboard, window,
    widget::image::{self, Handle, Image},
    Application, Command, ContentFit, Element, Event, Length, Size, Subscription, Theme,
};
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{
    atomic::{AtomicBool, AtomicU64, Ordering},
    Arc, Mutex,
};
use std::thread;
use std::time::Instant;

#[derive(Default)]
struct SharedState {
    framebuffer: Arc<Mutex<Vec<u32>>>,
    frame_version: AtomicU64,
    pending_keys: Mutex<Vec<(bool, u8)>>,
    title: Mutex<String>,
    stop: AtomicBool,
}

#[derive(Debug, Clone)]
enum Message {
    Tick,
    KeyEvent(bool, keyboard::Key),
}

struct FrameWindow {
    shared: Arc<SharedState>,
    last_version: u64,
    image_handle: Handle,
}

fn map_key_to_doom(key: &keyboard::Key) -> Option<u8> {
    match key {
        keyboard::Key::Named(keyboard::key::Named::ArrowUp) => Some(0xad),
        keyboard::Key::Named(keyboard::key::Named::ArrowDown) => Some(0xaf),
        keyboard::Key::Named(keyboard::key::Named::ArrowLeft) => Some(0xac),
        keyboard::Key::Named(keyboard::key::Named::ArrowRight) => Some(0xae),
        keyboard::Key::Named(keyboard::key::Named::Enter) => Some(13),
        keyboard::Key::Named(keyboard::key::Named::Escape) => Some(27),
        keyboard::Key::Named(keyboard::key::Named::Space) => Some(0xa2),   // USE
        keyboard::Key::Named(keyboard::key::Named::Control) => Some(0xa3), // FIRE
        keyboard::Key::Named(keyboard::key::Named::Shift) => Some(0xb6),   // RSHIFT (run)
        keyboard::Key::Named(keyboard::key::Named::Tab) => Some(9),        // Automap
        keyboard::Key::Character(s) => match s.as_str() {
            "w" | "W" => Some(0xad), // Forward
            "s" | "S" => Some(0xaf), // Backward
            "a" | "A" => Some(0xac), // Turn left
            "d" | "D" => Some(0xae), // Turn right
            "e" | "E" => Some(0xa2), // USE
            "f" | "F" => Some(0xa3), // FIRE
            _ => s.bytes().next().map(|b| b.to_ascii_lowercase()),
        },
        _ => None,
    }
}

impl Application for FrameWindow {
    type Executor = executor::Default;
    type Message = Message;
    type Theme = Theme;
    type Flags = Arc<SharedState>;

    fn new(shared: Self::Flags) -> (Self, Command<Message>) {
        let image_handle = {
            let fb = shared.framebuffer.lock().unwrap();
            let rgba = framebuffer_to_rgba_bytes(&fb);
            Handle::from_pixels(SCREEN_WIDTH as u32, SCREEN_HEIGHT as u32, rgba)
        };
        let last_version = shared.frame_version.load(Ordering::Relaxed);
        (
            FrameWindow {
                shared,
                last_version,
                image_handle,
            },
            Command::none(),
        )
    }

    fn title(&self) -> String {
        self.shared.title.lock().unwrap().clone()
    }

    fn update(&mut self, message: Message) -> Command<Message> {
        match message {
            Message::Tick => {
                let ver = self.shared.frame_version.load(Ordering::Acquire);
                if ver != self.last_version {
                    self.last_version = ver;
                    let fb = self.shared.framebuffer.lock().unwrap();
                    let rgba = framebuffer_to_rgba_bytes(&fb);
                    self.image_handle =
                        Handle::from_pixels(SCREEN_WIDTH as u32, SCREEN_HEIGHT as u32, rgba);
                }
            }
            Message::KeyEvent(pressed, key) => {
                if let Some(code) = map_key_to_doom(&key) {
                    self.shared.pending_keys.lock().unwrap().push((pressed, code));
                }
            }
        }
        Command::none()
    }

    fn subscription(&self) -> Subscription<Message> {
        let tick = window::frames().map(|_| Message::Tick);
        let keys = event::listen_with(|ev, _status| match ev {
            Event::Keyboard(keyboard::Event::KeyPressed { key, .. }) => {
                Some(Message::KeyEvent(true, key))
            }
            Event::Keyboard(keyboard::Event::KeyReleased { key, .. }) => {
                Some(Message::KeyEvent(false, key))
            }
            _ => None,
        });
        Subscription::batch([tick, keys])
    }

    fn view(&self) -> Element<'_, Message> {
        Image::new(self.image_handle.clone())
            .content_fit(ContentFit::Contain)
            .width(Length::Fill)
            .height(Length::Fill)
            .filter_method(image::FilterMethod::Nearest)
            .into()
    }
}

fn spawn_emulator_thread(input_path: String, shared: Arc<SharedState>) {
    thread::spawn(move || {
        let mut egraph = EGraph::default();
        if let Err(e) = egraph.add_command(
            "draw".to_string(),
            Arc::new(DrawCommand::new(shared.framebuffer.clone())),
        ) {
            eprintln!("Failed to register draw command: {}", e);
            return;
        }

        let is_degg = input_path.ends_with(".degg");
        if is_degg {
            match load_degg_into_egraph(&mut egraph, "riscv.egg", &input_path) {
                Ok((ni, nd)) => println!("Loaded {} ({} instrs, {} data words)", input_path, ni, nd),
                Err(e) => {
                    eprintln!("Failed to load {}: {}", input_path, e);
                    return;
                }
            }
            // Start right after _start BSS zero loop since RAM defaults to 0
            let _ = egraph.set_i64("reg", &[2], 0x84000000);
            let _ = egraph.set_i64("pc", &[], 0x80000028);
        } else {
            let src = match fs::read_to_string(&input_path) {
                Ok(s) => s,
                Err(e) => {
                    eprintln!("Failed to read {}: {}", input_path, e);
                    return;
                }
            };
            if let Err(e) = egraph.parse_and_run_program(Some(input_path.clone()), &src) {
                eprintln!("Error running {}: {}", input_path, e);
                return;
            }
            shared.frame_version.fetch_add(1, Ordering::Release);
            if input_path.contains("framebuffer_test") {
                return;
            }
        }

        let wad_dirs = vec![PathBuf::from("."), PathBuf::from("doomgeneric")];
        let mut host = SyscallHost::new(shared.framebuffer.clone(), wad_dirs);
        let t_start = Instant::now();

        while !shared.stop.load(Ordering::Relaxed) && !host.exited {
            // Drain any pending keyboard inputs into SyscallHost's DG_GetKey queue
            let keys: Vec<(bool, u8)> = {
                let mut q = shared.pending_keys.lock().unwrap();
                std::mem::take(&mut *q)
            };
            for (pressed, k) in keys {
                host.push_key(pressed, k);
            }

            match host.run_steps_df(&mut egraph, 20_000) {
                Ok((steps, frames)) => {
                    if frames > 0 {
                        let sps = host.total_steps as f64 / t_start.elapsed().as_secs_f64().max(1e-6);
                        *shared.title.lock().unwrap() = format!(
                            "{} — DoomedEgg ({:.2}M steps/s, frame #{})",
                            host.window_title,
                            sps / 1e6,
                            host.frame_count
                        );
                        shared.frame_version.fetch_add(1, Ordering::Release);
                    }
                    if steps == 0 {
                        break;
                    }
                }
                Err(e) => {
                    eprintln!("Emulator error: {}", e);
                    break;
                }
            }
        }
    });
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    let input_path = args.get(1).cloned().unwrap_or_else(|| {
        if Path::new("doom.degg").exists() {
            "doom.degg".to_string()
        } else {
            "framebuffer_test.egg".to_string()
        }
    });

    let shared = Arc::new(SharedState {
        framebuffer: Arc::new(Mutex::new(vec![0u32; SCREEN_PIXELS])),
        frame_version: AtomicU64::new(0),
        pending_keys: Mutex::new(Vec::new()),
        title: Mutex::new("DoomedEgg Frame Viewer".to_string()),
        stop: AtomicBool::new(false),
    });

    spawn_emulator_thread(input_path, shared.clone());

    let settings = iced::Settings {
        window: iced::window::Settings {
            size: Size::new(SCREEN_WIDTH as f32, SCREEN_HEIGHT as f32),
            resizable: true,
            ..Default::default()
        },
        flags: shared.clone(),
        ..Default::default()
    };

    FrameWindow::run(settings)?;
    shared.stop.store(true, Ordering::Relaxed);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_rgba_conversion() {
        let mut fb = vec![0u32; SCREEN_PIXELS];
        fb[0] = 0x00FF8040;
        let rgba = framebuffer_to_rgba_bytes(&fb);
        assert_eq!(&rgba[0..4], &[0xFF, 0x80, 0x40, 0xFF]);
    }
}

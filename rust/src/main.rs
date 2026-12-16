// SnapScale (Rust edition) — fit an image under a maximum file size.
// Command-line tool implementing the shared algorithm in docs/TARGET_SIZE.md.
//
// Build:  cargo build --release
// Usage:  snapscale <input> <output> [--max-kb N | --max-mb N]
//         [--format jpg|webp|png|auto] [--strategy balanced|resolution|quality]
//         [--quality 85]
// KB means 1000 bytes. PNG/WebP are lossless in this edition (scale-only fit);
// JPEG uses a quality search. Exit codes: 0 = fits, 2 = smallest possible
// still over target, 1 = usage/IO error.

use image::codecs::jpeg::JpegEncoder;
use image::codecs::png::{CompressionType, FilterType as PngFilterType, PngEncoder};
use image::codecs::webp::WebPEncoder;
use image::imageops::FilterType as ResizeFilter;
use image::{DynamicImage, ImageEncoder};
use std::collections::HashMap;
use std::io::Cursor;
use std::path::Path;
use std::process::exit;

#[derive(Clone, Copy, PartialEq)]
enum Fmt {
    Jpg,
    Png,
    Webp,
}

struct Fitter {
    src: DynamicImage,
    fmt: Fmt,
    target: usize,
    cache: HashMap<(u32, i32), usize>,
}

impl Fitter {
    fn min_w(&self) -> u32 {
        self.src.width().min(16)
    }
    fn dims(&self, w: u32) -> (u32, u32) {
        let aspect = self.src.height() as f64 / self.src.width() as f64;
        (w, ((w as f64 * aspect).round() as u32).max(1))
    }
    fn encode(&self, img: &DynamicImage, q: i32) -> Vec<u8> {
        let mut buf: Vec<u8> = Vec::new();
        let result = match self.fmt {
            Fmt::Jpg => {
                let mut enc = JpegEncoder::new_with_quality(Cursor::new(&mut buf), q.clamp(1, 100) as u8);
                enc.encode_image(img)
            }
            Fmt::Png => {
                let enc = PngEncoder::new_with_quality(
                    Cursor::new(&mut buf),
                    CompressionType::Fast,
                    PngFilterType::Adaptive,
                );
                enc.write_image(img.as_bytes(), img.width(), img.height(), img.color().into())
            }
            Fmt::Webp => {
                let enc = WebPEncoder::new_lossless(Cursor::new(&mut buf));
                enc.write_image(img.as_bytes(), img.width(), img.height(), img.color().into())
            }
        };
        if result.is_err() {
            return Vec::new();
        }
        buf
    }
    fn size_at(&mut self, w: u32, q: i32) -> usize {
        let key = (w, if self.fmt == Fmt::Png || self.fmt == Fmt::Webp { 0 } else { q });
        if let Some(n) = self.cache.get(&key) {
            return *n;
        }
        let (ww, hh) = self.dims(w);
        let resized = self.src.resize(ww, hh, ResizeFilter::Lanczos3);
        let bytes = self.encode(&resized, q);
        let n = if bytes.is_empty() { usize::MAX } else { bytes.len() };
        self.cache.insert(key, n);
        n
    }
    fn search_quality(&mut self, w: u32, qlo: i32, qhi: i32) -> Option<(i32, usize)> {
        let (mut lo, mut hi, mut ans) = (qlo, qhi, None);
        while lo <= hi {
            let mid = (lo + hi) / 2;
            let n = self.size_at(w, mid);
            if n <= self.target {
                ans = Some((mid, n));
                lo = mid + 1;
            } else if mid == 0 {
                break;
            } else {
                hi = mid - 1;
            }
        }
        ans
    }
    fn search_width(&mut self, q: i32) -> Option<(u32, usize)> {
        let (mut lo, mut hi, mut ans) = (self.min_w(), self.src.width(), None);
        while lo <= hi {
            let mid = lo + (hi - lo) / 2;
            let n = self.size_at(mid, q);
            if n <= self.target {
                ans = Some((mid, n));
                lo = mid + 1;
            } else if mid == 0 {
                break;
            } else {
                hi = mid - 1;
            }
        }
        ans
    }

    fn run(&mut self, strategy: &str, base_quality: i32) -> (u32, u32, i32, usize) {
        let src_w = self.src.width();
        if self.fmt != Fmt::Jpg {
            let n0 = self.size_at(src_w, 0);
            if n0 <= self.target {
                return (src_w, self.src.height(), 0, n0);
            }
            let mut w = self.search_width(0).map(|f| f.0).unwrap_or(self.min_w());
            let mut guard = 0;
            while self.size_at(w, 0) > self.target && w > self.min_w() && guard < 60 {
                w = (w as f64 * 0.97) as u32;
                w = w.max(self.min_w());
                guard += 1;
            }
            let (ww, hh) = self.dims(w);
            let n = self.size_at(w, 0);
            return (ww, hh, 0, n);
        }
        let q_base = base_quality.clamp(50, 95);
        let mut native: Option<(i32, usize)> = None;
        if strategy == "balanced" || strategy == "resolution" {
            native = self.search_quality(src_w, 35, 97);
            if let Some((q, n)) = native {
                if strategy == "resolution" || q >= 60 {
                    return (src_w, self.src.height(), q, n);
                }
            }
        }
        let mut w = if self.size_at(src_w, q_base) <= self.target {
            src_w
        } else {
            self.search_width(q_base).map(|f| f.0).unwrap_or(self.min_w())
        };
        let mut guard = 0;
        while self.size_at(w, q_base) > self.target && w > self.min_w() && guard < 80 {
            w = (w as f64 * 0.97) as u32;
            w = w.max(self.min_w());
            guard += 1;
        }
        if strategy == "quality" {
            let (ww, hh) = self.dims(w);
            let n = self.size_at(w, q_base);
            return (ww, hh, q_base, n);
        }
        if let Some((q, _n)) = self.search_quality(w, 35, 97) {
            let (ww, hh) = self.dims(w);
            let n = self.size_at(w, q);
            return (ww, hh, q, n);
        }
        if let Some((q, n)) = native {
            return (src_w, self.src.height(), q, n);
        }
        let (ww, hh) = self.dims(w);
        let n = self.size_at(w, 35);
        (ww, hh, 35, n)
    }
}

fn usage() -> ! {
    eprintln!(
        "usage: snapscale <input> <output> [--max-kb N | --max-mb N]\n       [--format jpg|webp|png|auto] [--strategy balanced|resolution|quality] [--quality 85]"
    );
    exit(1)
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 3 {
        usage();
    }
    let input = &args[1];
    let output = &args[2];
    let mut target: usize = 500_000;
    let mut format: Option<Fmt> = None;
    let mut strategy = "balanced".to_string();
    let mut base_quality: i32 = 85;

    let mut i = 3;
    while i < args.len() {
        let arg = args[i].as_str();
        let next = |i: &mut usize| -> String {
            if *i + 1 >= args.len() {
                eprintln!("missing value for option");
                exit(1);
            }
            *i += 1;
            args[*i].clone()
        };
        match arg {
            "--max-kb" => target = (next(&mut i).parse::<f64>().unwrap_or(500.0) * 1000.0) as usize,
            "--max-mb" => target = (next(&mut i).parse::<f64>().unwrap_or(0.5) * 1_000_000.0) as usize,
            "--format" => {
                format = Some(match next(&mut i).to_lowercase().as_str() {
                    "jpg" | "jpeg" => Fmt::Jpg,
                    "png" => Fmt::Png,
                    "webp" => Fmt::Webp,
                    other => {
                        eprintln!("unsupported format '{other}'");
                        exit(1);
                    }
                });
            }
            "--strategy" => {
                strategy = next(&mut i).to_lowercase();
                if !["balanced", "resolution", "quality"].contains(&strategy.as_str()) {
                    eprintln!("unknown strategy '{strategy}'");
                    exit(1);
                }
            }
            "--quality" => base_quality = next(&mut i).parse().unwrap_or(85),
            other => {
                eprintln!("unknown option: {other}");
                usage();
            }
        }
        i += 1;
    }

    let fmt = match format {
        Some(f) => f,
        None => {
            let ext = Path::new(output)
                .extension()
                .map(|e| e.to_string_lossy().to_lowercase())
                .unwrap_or_default();
            match ext.as_str() {
                "jpg" | "jpeg" => Fmt::Jpg,
                "png" => Fmt::Png,
                "webp" => Fmt::Webp,
                _ => {
                    eprintln!("cannot infer format from '{output}' (use --format)");
                    exit(1);
                }
            }
        }
    };
    if target < 1 {
        target = 1;
    }

    let src = match image::open(input) {
        Ok(img) => img,
        Err(e) => {
            eprintln!("could not load '{input}': {e}");
            exit(1);
        }
    };

    let mut fitter = Fitter {
        src,
        fmt,
        target,
        cache: HashMap::new(),
    };
    let (w, h, q, _n) = fitter.run(&strategy, base_quality);
    let resized = fitter.src.resize(w, h, ResizeFilter::Lanczos3);
    let bytes = fitter.encode(&resized, q);
    if bytes.is_empty() {
        eprintln!("encoding failed");
        exit(1);
    }
    if let Err(e) = std::fs::write(output, &bytes) {
        eprintln!("could not write '{output}': {e}");
        exit(1);
    }
    let fmt_name = match fmt {
        Fmt::Jpg => "jpg",
        Fmt::Png => "png",
        Fmt::Webp => "webp",
    };
    let fits = bytes.len() <= target;
    println!(
        "{}x{} {} q{} {} bytes (target {}) {} -> {}",
        w,
        h,
        fmt_name,
        if fmt == Fmt::Jpg { q.to_string() } else { "-".to_string() },
        bytes.len(),
        target,
        if fits { "fits" } else { "OVER TARGET (smallest possible)" },
        output
    );
    exit(if fits { 0 } else { 2 });
}

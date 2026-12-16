// SnapScale (C++ edition) — fit an image under a maximum file size.
// Command-line tool implementing the shared algorithm in docs/TARGET_SIZE.md.
// Dependencies: only the single-header stb libraries in third_party/
// (stb_image, stb_image_write, stb_image_resize2 — public domain).
//
// Build (any C++17 compiler), e.g.:
//   g++ -O2 -std=c++17 -o snapscale snapscale.cpp -lm
//   zig c++ -O2 -std=c++17 -o snapscale.exe snapscale.cpp
//   cl /O2 /std:c++17 snapscale.cpp
//
// Usage:
//   snapscale <input> <output> [--max-kb N | --max-mb N]
//            [--format jpg|png|auto] [--strategy balanced|resolution|quality]
//            [--quality 85]

#define STB_IMAGE_IMPLEMENTATION
#include "third_party/stb_image.h"
#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "third_party/stb_image_write.h"
#define STB_IMAGE_RESIZE_IMPLEMENTATION
#include "third_party/stb_image_resize2.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace {

struct Image {
    int w = 0, h = 0, comp = 0;
    std::vector<unsigned char> data;
};

std::string lower(std::string s) {
    for (auto& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

std::string extension_of(const std::string& path) {
    auto pos = path.find_last_of('.');
    if (pos == std::string::npos) return "";
    return lower(path.substr(pos));
}

Image resize_to(const Image& src, int ow, int oh) {
    if (ow == src.w && oh == src.h) return src;
    Image dst;
    dst.w = ow; dst.h = oh; dst.comp = src.comp;
    dst.data.resize(static_cast<size_t>(ow) * oh * src.comp);
    stbir_pixel_layout layout;
    switch (src.comp) {
        case 1: layout = STBIR_1CHANNEL; break;
        case 2: layout = STBIR_2CHANNEL; break;
        case 4: layout = STBIR_RGBA; break;
        default: layout = STBIR_RGB; break;
    }
    unsigned char* ok = stbir_resize_uint8_srgb(
        src.data.data(), src.w, src.h, 0,
        dst.data.data(), ow, oh, 0, layout);
    if (!ok) { dst = src; }
    return dst;
}

// Flatten alpha onto white (for JPEG, mirroring the Python edition).
Image flatten_for_jpeg(const Image& img) {
    if (img.comp == 4) {
        Image out; out.w = img.w; out.h = img.h; out.comp = 3;
        out.data.resize(static_cast<size_t>(img.w) * img.h * 3);
        for (size_t i = 0, j = 0; i + 3 < img.data.size(); i += 4, j += 3) {
            unsigned a = img.data[i + 3];
            for (int c = 0; c < 3; ++c)
                out.data[j + c] = static_cast<unsigned char>(
                    (img.data[i + c] * a + 255 * (255 - a)) / 255);
        }
        return out;
    }
    if (img.comp == 2) {  // grey+alpha -> grey
        Image out; out.w = img.w; out.h = img.h; out.comp = 1;
        out.data.resize(static_cast<size_t>(img.w) * img.h);
        for (size_t i = 0, j = 0; i + 1 < img.data.size(); i += 2, ++j)
            out.data[j] = img.data[i];
        return out;
    }
    return img;
}

void append_bytes(void* ctx, void* data, int size) {
    auto* v = static_cast<std::vector<unsigned char>*>(ctx);
    auto* b = static_cast<unsigned char*>(data);
    v->insert(v->end(), b, b + size);
}

std::vector<unsigned char> encode(const Image& img, const std::string& fmt, int quality) {
    std::vector<unsigned char> out;
    if (fmt == "jpg") {
        Image flat = flatten_for_jpeg(img);
        int ok = stbi_write_jpg_to_func(append_bytes, &out, flat.w, flat.h, flat.comp,
                                        flat.data.data(), quality);
        if (!ok) out.clear();
    } else {  // png
        int len = 0;
        unsigned char* mem = stbi_write_png_to_mem(img.data.data(), img.w * img.comp,
                                                   img.w, img.h, img.comp, &len);
        if (mem && len > 0) {
            out.assign(mem, mem + len);
            free(mem);
        }
    }
    return out;
}

struct Fitter {
    Image src;
    std::string fmt;
    long long target = 500000;
    std::map<long long, long long> cache;

    int min_w() const { return std::min(16, src.w); }
    std::pair<int, int> dims(int w) const {
        double aspect = static_cast<double>(src.h) / src.w;
        return {w, std::max(1, static_cast<int>(std::lround(w * aspect)))};
    }
    long long size_at(int w, int q) {
        long long key = (static_cast<long long>(w) << 8) | (fmt == "png" ? 0 : q);
        auto it = cache.find(key);
        if (it != cache.end()) return it->second;
        auto [ww, hh] = dims(w);
        Image resized = resize_to(src, ww, hh);
        long long n = static_cast<long long>(encode(resized, fmt, q).size());
        cache[key] = n;
        return n;
    }
    // Largest q in [qlo, qhi] fitting target, or {-1, 0}.
    std::pair<int, long long> search_quality(int w, int qlo, int qhi) {
        int lo = qlo, hi = qhi, best_q = -1;
        long long best_n = 0;
        while (lo <= hi) {
            int mid = (lo + hi) / 2;
            long long n = size_at(w, mid);
            if (n <= target) { best_q = mid; best_n = n; lo = mid + 1; }
            else { hi = mid - 1; }
        }
        return {best_q, best_n};
    }
    // Largest width in [min_w, src.w] fitting target at quality q, or {-1, 0}.
    std::pair<int, long long> search_width(int q) {
        int lo = min_w(), hi = src.w, best_w = -1;
        long long best_n = 0;
        while (lo <= hi) {
            int mid = (lo + hi) / 2;
            long long n = size_at(mid, q);
            if (n <= target) { best_w = mid; best_n = n; lo = mid + 1; }
            else { hi = mid - 1; }
        }
        return {best_w, best_n};
    }

    struct Result { int w, h, q; long long bytes; };

    Result run(const std::string& strategy, int base_quality) {
        if (fmt == "png") {
            long long n0 = size_at(src.w, 0);
            if (n0 <= target) return {src.w, src.h, 0, n0};
            auto found = search_width(0);
            int w = found.first > 0 ? found.first : min_w();
            int guard = 0;
            while (size_at(w, 0) > target && w > min_w() && guard++ < 60)
                w = std::max(min_w(), static_cast<int>(w * 0.97));
            auto [ww, hh] = dims(w);
            return {ww, hh, 0, size_at(w, 0)};
        }
        int q_base = std::max(50, std::min(95, base_quality));
        std::pair<int, long long> native{-1, 0};
        if (strategy == "balanced" || strategy == "resolution") {
            native = search_quality(src.w, 35, 97);
            if (native.first > 0 && (strategy == "resolution" || native.first >= 60))
                return {src.w, src.h, native.first, native.second};
        }
        int w;
        if (size_at(src.w, q_base) <= target) {
            w = src.w;
        } else {
            auto found = search_width(q_base);
            w = found.first > 0 ? found.first : min_w();
        }
        int guard = 0;
        while (size_at(w, q_base) > target && w > min_w() && guard++ < 80)
            w = std::max(min_w(), static_cast<int>(w * 0.97));
        if (strategy == "quality") {
            auto [ww, hh] = dims(w);
            return {ww, hh, q_base, size_at(w, q_base)};
        }
        auto polished = search_quality(w, 35, 97);
        if (polished.first > 0) {
            auto [ww, hh] = dims(w);
            return {ww, hh, polished.first, polished.second};
        }
        if (native.first > 0)
            return {src.w, src.h, native.first, native.second};
        auto [ww, hh] = dims(w);
        return {ww, hh, 35, size_at(w, 35)};
    }
};

void usage() {
    std::fprintf(stderr,
        "usage: snapscale <input> <output> [--max-kb N | --max-mb N]\n"
        "       [--format jpg|png|auto] [--strategy balanced|resolution|quality]\n"
        "       [--quality 85]\n");
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 3) { usage(); return 1; }
    std::string input = argv[1];
    std::string output = argv[2];
    long long target = 500000;
    std::string format = "auto";
    std::string strategy = "balanced";
    int base_quality = 85;

    for (int i = 3; i < argc; ++i) {
        std::string arg = argv[i];
        auto next = [&](const char* name) -> std::string {
            if (i + 1 >= argc) { std::fprintf(stderr, "%s needs a value\n", name); std::exit(1); }
            return argv[++i];
        };
        if (arg == "--max-kb") target = static_cast<long long>(std::atof(next("--max-kb").c_str()) * 1000.0);
        else if (arg == "--max-mb") target = static_cast<long long>(std::atof(next("--max-mb").c_str()) * 1000000.0);
        else if (arg == "--format") format = lower(next("--format"));
        else if (arg == "--strategy") strategy = lower(next("--strategy"));
        else if (arg == "--quality") base_quality = std::atoi(next("--quality").c_str());
        else { std::fprintf(stderr, "unknown option: %s\n", arg.c_str()); usage(); return 1; }
    }
    if (format == "auto") {
        std::string ext = extension_of(output);
        if (ext == ".jpg" || ext == ".jpeg") format = "jpg";
        else if (ext == ".png") format = "png";
        else {
            std::fprintf(stderr, "cannot infer format from '%s' (use --format jpg|png)\n", output.c_str());
            return 1;
        }
    }
    if (format != "jpg" && format != "png") {
        std::fprintf(stderr, "unsupported format '%s' (this edition writes JPG/PNG; no WebP in stb)\n", format.c_str());
        return 1;
    }
    if (strategy != "balanced" && strategy != "resolution" && strategy != "quality") {
        std::fprintf(stderr, "unknown strategy '%s'\n", strategy.c_str());
        return 1;
    }
    if (target < 1) target = 1;

    int w = 0, h = 0, comp = 0;
    unsigned char* raw = stbi_load(input.c_str(), &w, &h, &comp, 0);
    if (!raw) {
        std::fprintf(stderr, "could not load '%s': %s\n", input.c_str(), stbi_failure_reason());
        return 1;
    }
    Fitter fitter;
    fitter.src = {w, h, comp, std::vector<unsigned char>(raw, raw + static_cast<size_t>(w) * h * comp)};
    stbi_image_free(raw);
    fitter.fmt = format;
    fitter.target = target;

    Fitter::Result r = fitter.run(strategy, base_quality);
    Image resized = resize_to(fitter.src, r.w, r.h);
    std::vector<unsigned char> bytes = encode(resized, format, r.q);
    if (bytes.empty()) {
        std::fprintf(stderr, "encoding failed\n");
        return 1;
    }
    FILE* fh = std::fopen(output.c_str(), "wb");
    if (!fh) { std::fprintf(stderr, "could not write '%s'\n", output.c_str()); return 1; }
    std::fwrite(bytes.data(), 1, bytes.size(), fh);
    std::fclose(fh);

    bool fits = static_cast<long long>(bytes.size()) <= target;
    std::printf("%dx%d %s q%s %lld bytes (target %lld) %s -> %s\n",
                r.w, r.h, format.c_str(),
                format == "png" ? "-" : std::to_string(r.q).c_str(),
                static_cast<long long>(bytes.size()), target,
                fits ? "fits" : "OVER TARGET (smallest possible)", output.c_str());
    return fits ? 0 : 2;
}

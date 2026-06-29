"""
Intro + Segment Joiner  (cloud-ready)
-------------------------------------
Ek INTRO video (e.g. 2 sec) + ek SEGMENT video upload karo,
output me dono ek hi video me jud kar aate hain (intro pehle, phir segment).

- Resolution / fps / audio alag-alag ho tab bhi handle karta hai
  (har clip ko ek common format me normalize karke jodta hai -> koi glitch nahi).
- Intro ke paas audio na ho to silent audio daal deta hai.

Runs on:
  * Streamlit Community Cloud  (ffmpeg aata hai packages.txt se)
  * Local Windows/Mac/Linux     (ffmpeg PATH se ya Downloads folder se)
"""

import os
import shutil
import subprocess
import tempfile
import streamlit as st

# ---------------------------------------------------------------- ffmpeg paths
# Prefer ffmpeg from PATH (works on Streamlit Cloud + any OS),
# then a known local Windows build, then a bare "ffmpeg" name.
_FF_FALLBACKS = [
    r"C:/Users/Sameer/Downloads/ffmpeg-8.0.1-essentials_build/ffmpeg-8.0.1-essentials_build/bin/ffmpeg.exe",
]


def _resolve_ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    for c in _FF_FALLBACKS:
        if os.path.exists(c):
            return c
    return "ffmpeg"  # last resort: hope it's on PATH at run time


def _derive_ffprobe(ff):
    p = shutil.which("ffprobe")
    if p:
        return p
    low = ff.lower()
    if low.endswith("ffmpeg.exe"):
        return ff[:-len("ffmpeg.exe")] + "ffprobe.exe"
    if low.endswith("ffmpeg"):
        return ff[:-len("ffmpeg")] + "ffprobe"
    return "ffprobe"


FF = _resolve_ffmpeg()
FFPROBE = _derive_ffprobe(FF)


# ---------------------------------------------------------------- ffprobe utils
def probe_video(path):
    """Return (width, height, fps) of the first video stream."""
    try:
        out = subprocess.run(
            [FFPROBE, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,r_frame_rate",
             "-of", "default=noprint_wrappers=1:nokey=0", path],
            capture_output=True, text=True,
        ).stdout
        w = h = None
        fps = 30.0
        for line in out.splitlines():
            if line.startswith("width="):
                w = int(line.split("=", 1)[1])
            elif line.startswith("height="):
                h = int(line.split("=", 1)[1])
            elif line.startswith("r_frame_rate="):
                val = line.split("=", 1)[1].strip()
                if "/" in val:
                    a, b = val.split("/")
                    if float(b) != 0:
                        fps = float(a) / float(b)
                else:
                    fps = float(val)
        if not fps or fps <= 0 or fps > 120:
            fps = 30.0
        return w, h, round(fps, 3)
    except Exception:
        return None, None, 30.0


def has_audio(path):
    try:
        out = subprocess.run(
            [FFPROBE, "-v", "error", "-select_streams", "a",
             "-show_entries", "stream=index", "-of", "csv=p=0", path],
            capture_output=True, text=True,
        ).stdout
        return bool(out.strip())
    except Exception:
        return False


# ---------------------------------------------------------------- normalize/join
def normalize_clip(src, dst, w, h, fps, log):
    """Re-encode one clip to a common .ts (same res/fps/audio) for clean concat."""
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p")
    if has_audio(src):
        cmd = [FF, "-y", "-i", src,
               "-vf", vf,
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
               "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
               "-af", "aresample=async=1:first_pts=0",
               "-fps_mode", "cfr", dst]
    else:
        # no audio in this clip -> generate silent stereo track
        cmd = [FF, "-y", "-i", src,
               "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
               "-shortest",
               "-map", "0:v:0", "-map", "1:a:0",
               "-vf", vf,
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
               "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
               "-fps_mode", "cfr", dst]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        log.append(r.stderr[-1500:])
        raise RuntimeError(f"normalize failed for {os.path.basename(src)}")


def join_videos(intro_path, segment_path, out_path, intro_first, force_res, log):
    # canonical format comes from the SEGMENT (main content)
    sw, sh, sfps = probe_video(segment_path)
    if force_res:
        w, h = force_res
    else:
        w, h = sw or 1280, sh or 720
    # keep dims even (h264 needs even)
    w -= w % 2
    h -= h % 2
    fps = sfps or 30.0

    workdir = tempfile.mkdtemp(prefix="join_")
    try:
        order = [intro_path, segment_path] if intro_first else [segment_path, intro_path]
        parts = []
        for i, src in enumerate(order):
            dst = os.path.join(workdir, f"part_{i}.ts")
            normalize_clip(src, dst, w, h, fps, log)
            parts.append(dst)

        listfile = os.path.join(workdir, "list.txt")
        with open(listfile, "w", encoding="utf-8") as f:
            for p in parts:
                f.write("file '%s'\n" % p.replace("\\", "/"))

        cmd = [FF, "-y", "-f", "concat", "-safe", "0", "-i", listfile,
               "-c", "copy", "-movflags", "+faststart", out_path]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            log.append(r.stderr[-1500:])
            raise RuntimeError("concat failed")
        return (w, h, fps)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# ---------------------------------------------------------------- UI
st.set_page_config(page_title="Intro + Segment Joiner", page_icon="🎬", layout="centered")
st.title("🎬 Intro + Segment Joiner")
st.caption("Intro video + Segment upload karo → dono jud kar ek video milega.")

# ffmpeg availability check (clear message on cloud if missing)
_ff_ok = bool(shutil.which("ffmpeg")) or any(os.path.exists(c) for c in _FF_FALLBACKS)
if not _ff_ok:
    st.error("ffmpeg nahi mila is server par. (Cloud par 'packages.txt' me 'ffmpeg' hona chahiye.)")
    st.stop()

col1, col2 = st.columns(2)
with col1:
    intro_file = st.file_uploader("① Intro video", type=["mp4", "mov", "mkv", "avi", "webm", "m4v"])
with col2:
    seg_file = st.file_uploader("② Segment video", type=["mp4", "mov", "mkv", "avi", "webm", "m4v"])

pos = st.radio("Intro kahan lage?", ["Start me (intro → segment)", "End me (segment → intro)"], index=0)
intro_first = pos.startswith("Start")

res_choice = st.selectbox(
    "Output resolution",
    ["Auto (segment jaisa)", "1920×1080 (landscape)", "1080×1920 (reels/shorts)", "1280×720"],
    index=0,
)
RES_MAP = {
    "1920×1080 (landscape)": (1920, 1080),
    "1080×1920 (reels/shorts)": (1080, 1920),
    "1280×720": (1280, 720),
}
force_res = RES_MAP.get(res_choice)

go = st.button("🔗 Jodo (Join)", type="primary", use_container_width=True,
               disabled=not (intro_file and seg_file))

if go:
    tmp = tempfile.mkdtemp(prefix="upload_")
    try:
        intro_path = os.path.join(tmp, "intro_" + (intro_file.name or "intro.mp4"))
        seg_path = os.path.join(tmp, "segment_" + (seg_file.name or "segment.mp4"))
        with open(intro_path, "wb") as f:
            f.write(intro_file.getbuffer())
        with open(seg_path, "wb") as f:
            f.write(seg_file.getbuffer())

        # quick validity check: both files must probe as readable video
        iw, _ih, _ifps = probe_video(intro_path)
        sw2, _sh2, _sfps = probe_video(seg_path)
        if iw is None or sw2 is None:
            bad = "Intro" if iw is None else "Segment"
            st.error(f"{bad} video read nahi ho payi — file corrupt ya unsupported format ho sakti hai. "
                     "Doosri file try karo (mp4 best chalta hai).")
            st.stop()

        out_path = os.path.join(tmp, "final_joined.mp4")
        log = []
        with st.spinner("Jod raha hu... (dono clips normalize ho rahe hain)"):
            try:
                w, h, fps = join_videos(intro_path, seg_path, out_path, intro_first, force_res, log)
            except Exception as e:
                st.error(f"Fail ho gaya: {e}")
                if log:
                    with st.expander("ffmpeg error detail"):
                        st.code(log[-1])
                st.stop()

        st.success(f"✅ Ho gaya! Output: {w}×{h} @ {fps:.0f}fps")
        with open(out_path, "rb") as f:
            data = f.read()
        st.video(data)
        st.download_button("⬇️ Download final video", data,
                           file_name="final_joined.mp4", mime="video/mp4",
                           use_container_width=True)
        st.caption(f"Size: {len(data) / 1024 / 1024:.1f} MB")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

st.divider()
st.caption("ℹ️ Free cloud par badi/lambi video slow ho sakti hai ya limit cross kar sakti hai. "
           "Bohot badi files ke liye local PC app use karo.")

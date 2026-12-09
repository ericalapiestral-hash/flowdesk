"""Original 9:16 motion graphics with narration-timed cuts and captions."""
import math
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageOps

from studio_sound import music_bed, voice_clips, voice_track

WIDTH, HEIGHT, FPS = 1080, 1920, 30
PALETTES = {
    "game": ("게임", "#0a1223", "#25375a", "#c8fa6a", "#86b7ff"),
    "meme": ("밈", "#261128", "#542850", "#ffd276", "#ffa7d8"),
    "trend": ("트렌드", "#081e23", "#174447", "#88f5ce", "#a5b9fb"),
    "studio": ("쇼츠", "#101425", "#35314f", "#ffe29b", "#baaaff"),
}


def wrapped(text, face, width):
    """Wrap on spaces and split a long Korean token when it exceeds the line."""
    lines = []
    line = ""
    for word in text.split():
        joined = f"{line} {word}" if line else word
        if face.getlength(joined) <= width:
            line = joined
            continue
        if line:
            lines.append(line)
            line = ""
        for char in word:
            if line and face.getlength(line + char) > width:
                lines.append(line)
                line = ""
            line += char
    return lines + ([line] if line else [])


def fitted(draw, xy, text, font, color, width, largest, lines, *, minimum=34):
    for size in range(largest, minimum - 1, -4):
        face = font(size, True)
        parts = wrapped(text, face, width)
        if len(parts) <= lines:
            break
    else:
        if len(parts) > lines:
            tail = parts[lines - 1]
            while face.getlength(tail + "…") > width:
                tail = tail[:-1]
            parts = [*parts[:lines - 1], tail + "…"]
    x, y = xy
    for line in parts:
        draw.text((x, y), line, font=face, fill=color, stroke_width=1, stroke_fill=color)
        y += round(size * 1.28)
    return y


def pill(draw, xy, text, font, foreground, fill):
    x, y = xy
    face = font(34, True)
    width = min(440, round(face.getlength(text)) + 48)
    draw.rounded_rectangle((x, y, x + width, y + 72), radius=36, fill=fill)
    draw.text((x + 24, y + 10), text, font=face, fill=foreground)


def game_art(draw, visual, colors, font):
    _, ink, surface, accent, second = colors
    if visual in {"hook", "source"}:
        shell = [(184, 953), (232, 791), (313, 737), (680, 737), (768, 790),
                 (821, 955), (805, 1000), (762, 1027), (705, 1018), (628, 940),
                 (376, 940), (305, 1018), (242, 1027), (198, 1006)]
        draw.polygon([(x, y + 17) for x, y in shell], fill=surface)
        draw.polygon(shell, fill=ink, outline=second, width=8)
        draw.rounded_rectangle((273, 818, 402, 863), radius=11, fill=second)
        draw.rounded_rectangle((316, 775, 359, 905), radius=11, fill=second)
        for x, y in ((668, 789), (628, 831), (707, 831), (668, 872)):
            color = accent if (x, y) == (707, 831) else second
            draw.ellipse((x - 17, y - 17, x + 17, y + 17), fill=color)
        draw.rounded_rectangle((439, 799, 564, 822), radius=11, fill=surface)
        for x in (453, 548):
            draw.rounded_rectangle((x - 23, 869, x + 23, 891), radius=11, fill=accent)
        return

    tracks = ((798, 690, "첫 번째"), (1002, 563, "두 번째"))
    if visual != "result":
        index = int(visual == "after")
        _, finish, label = tracks[index]
        tracks = ((876, finish, label),)
    for y, finish, label in tracks:
        draw.text((157, y - 100), label, font=font(39, True), fill=second)
        draw.rounded_rectangle((186, y - 7, 814, y + 7), radius=7, fill=surface)
        draw.rounded_rectangle((186, y - 7, finish, y + 7), radius=7, fill=accent)
        draw.ellipse((166, y - 20, 206, y + 20), fill=second)
        draw.ellipse((finish - 44, y - 44, finish + 44, y + 44), fill=ink, outline=accent, width=7)
        draw.line((finish, y, finish, y - 25), fill=accent, width=6)
        draw.line((finish, y, finish + 19, y + 9), fill=accent, width=6)
        if visual != "result":
            draw.text((158, y + 88), "입력", font=font(34, True), fill=second)
            draw.text((finish - 46, y + 88), "반응", font=font(34, True), fill=accent)


def meme_art(draw, visual, colors, font):
    _, ink, surface, accent, second = colors
    if visual in {"hook", "source"}:
        draw.rounded_rectangle((155, 721, 657, 904), radius=54, fill=second)
        draw.polygon(((214, 874), (294, 874), (214, 952)), fill=second)
        draw.rounded_rectangle((391, 903, 842, 1042), radius=52, fill=accent)
        draw.polygon(((752, 1009), (805, 1009), (805, 1095)), fill=accent)
        draw.text((223, 753), "설정", font=font(67, True), fill=ink)
        draw.text((617, 919), "반전", font=font(67, True), fill=ink)
        return

    morning = visual in {"after", "result"}
    sky = accent if morning else second
    draw.rounded_rectangle((144, 699, 857, 1092), radius=42, fill=surface, outline=sky, width=5)
    draw.ellipse((643, 748, 793, 898), fill=sky)
    if not morning:
        draw.ellipse((686, 717, 810, 839), fill=surface)
    for x, y in ((221, 780), (535, 820), (418, 747)):
        draw.line((x - 10, y, x + 10, y), fill=sky, width=4)
        draw.line((x, y - 10, x, y + 10), fill=sky, width=4)
    draw.polygon(((147, 1053), (305, 896), (421, 999), (506, 921), (673, 1069)), fill=ink)
    draw.rounded_rectangle((190, 889, 577, 1033), radius=28, fill=ink, outline=sky, width=6)
    draw.text((235, 906), "07:00" if morning else "23:55", font=font(74, True), fill=sky)


def route(draw, category, visual, colors, font):
    _, ink, surface, accent, second = colors
    x0, y0, x1, y1 = 84, 637, 918, 1156
    draw.rounded_rectangle((x0, y0, x1, y1), radius=52, fill=ink, outline=surface, width=5)
    for x in range(x0 + 34, x1 - 17, 55):
        for y in range(y0 + 34, y1 - 16, 55):
            draw.ellipse((x, y, x + 4, y + 4), fill=surface)
    if category == "meme":
        meme_art(draw, visual, colors, font)
    elif category == "game":
        game_art(draw, visual, colors, font)
    else:
        focus = 1 if visual in {"after", "result"} else 0
        for i, x in enumerate((146, 551)):
            shade = accent if i == focus else second
            draw.rounded_rectangle((x, 739, x + 302, 1012), radius=33, fill=surface, outline=shade, width=5)
            position = x + (151 if focus == 1 or i == 0 else 212)
            draw.line((x + 35, 875, x + 270, 875), fill=ink, width=4)
            draw.line((position, 769, position, 982), fill=ink, width=3)
            draw.ellipse((position - 40, 835, position + 40, 915), fill=shade)
        draw.line((460, 875, 535, 875), fill=accent, width=8)
        draw.line((509, 855, 535, 875, 509, 895), fill=accent, width=8)


def artwork(video, scene, index, count, font):
    source = video.get("shortSource") or {}
    category = source.get("category", "studio")
    colors = PALETTES.get(category, PALETTES["studio"])
    label, ink, surface, accent, second = colors
    base = ImageOps.colorize(Image.linear_gradient("L").resize((WIDTH, HEIGHT)), ink, surface)
    draw = ImageDraw.Draw(base)
    for x in range(24, WIDTH * 2, 105):
        draw.line((x, 0, x - HEIGHT // 3, HEIGHT), fill=ink, width=1)
    draw.rounded_rectangle((36, 154, 48, 670), radius=6, fill=accent)
    draw.arc((703, -167, 1237, 367), 0, 330, fill=surface, width=2)
    route(draw, category, scene.get("visual", ("before" if index % 2 == 0 else "after")), colors, font)

    overlay = Image.new("RGBA", (WIDTH, HEIGHT))
    text = ImageDraw.Draw(overlay)
    pill(text, (79, 177), label, font, ink, accent)
    title = scene.get("headline") or (video["title"] if index == 0 else scene["label"])
    fitted(text, (79, 283), title, font, "#ffffff", 830, 100, 2, minimum=52)
    kicker = scene.get("kicker")
    if kicker:
        fitted(text, (84, 561), kicker, font, second, 828, 32, 1, minimum=26)
    caption = scene.get("caption") or scene["text"]
    text.rounded_rectangle((77, 1259, 899, 1569), radius=37, fill=(*ImageColor.getrgb(ink), 244))
    text.rounded_rectangle((104, 1300, 115, 1378), radius=5, fill=accent)
    fitted(text, (141, 1300), caption, font, "#ffffff", 713, 70, 3, minimum=39)
    if count <= 8:
        for step in range(count):
            x = 85 + step * 96
            text.rounded_rectangle((x, 1621, x + 74, 1628), radius=3, fill=accent if step <= index else surface)
    else:
        text.rounded_rectangle((85, 1621, 835, 1628), radius=3, fill=surface)
        text.rounded_rectangle((85, 1621, 85 + 750 * (index + 1) / count, 1628), radius=3, fill=accent)
    if source and index == count - 1:
        fitted(text, (85, 1662), f"참고 · {source['channel']}", font, second, 760, 29, 1, minimum=25)
    return base, overlay


def invoke(ffmpeg, directory, *args):
    process = subprocess.run(
        [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
        cwd=directory, capture_output=True, timeout=120, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if process.returncode:
        raise RuntimeError("쇼츠 영상 합성에 실패했습니다. FFmpeg를 확인하세요.")


def captioned_scenes(scenes, font):
    for scene in scenes:
        if scene.get("caption"):
            yield scene
            continue
        lines = wrapped(scene["text"], font(64, True), 713)
        for start in range(0, len(lines), 3):
            yield {**scene, "text": " ".join(lines[start:start + 3])}


def render_short(video, destination, ffmpeg, font):
    scenes = list(captioned_scenes(video["scenes"], font))
    voiced = voice_clips(scenes)
    if voiced:
        rate, clips = voiced
        durations = [max(2.5, len(clip) / rate + 0.30) for clip in clips]
    else:
        durations = [max(2.5, min(11, len(scene["text"]) / 8.8 + 0.55)) for scene in scenes]
    frames = [math.ceil(duration * FPS) for duration in durations]
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        temp = Path(directory)
        playlist = []
        for index, (scene, count) in enumerate(zip(scenes, frames)):
            art, caption = artwork(video, scene, index, len(scenes), font)
            art.save(temp / "art.png", compress_level=2)
            caption.save(temp / "caption.png", compress_level=2)
            clip = f"cut-{index}.mp4"
            # Move the illustration while the text layer stays sharp and inside the mobile safe area.
            scale = f"1.01+0.055*(1-exp(-on/12))+0.035*on/{max(1, count-1)}"
            zoom = (f"[0:v]zoompan=z='{scale}':x='iw/2-iw/zoom/2':"
                    f"y='ih/2-ih/zoom/2':d={count}:s={WIDTH}x{HEIGHT}:fps={FPS}[art];"
                    "[art][1:v]overlay=eof_action=repeat,format=yuv420p[out]")
            invoke(ffmpeg, temp, "-i", "art.png", "-i", "caption.png", "-filter_complex_threads", "2",
                   "-filter_complex", zoom, "-map", "[out]", "-frames:v", str(count), "-an",
                   "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "20", clip)
            playlist.append(f"file '{clip}'")
        (temp / "cuts.txt").write_text("\n".join(playlist) + "\n", encoding="ascii")
        source = video.get("shortSource") or {}
        music_bed(temp / "music.wav", frames, FPS, source.get("category"))
        tracks = ["-i", "music.wav"]
        if voiced:
            voice_track(temp / "voice.wav", voiced, frames, FPS)
            tracks += ["-i", "voice.wav"]
            mix = "[1:a]volume=0.43[bed];[2:a]aresample=44100[voice];[bed][voice]amix=inputs=2:normalize=0,alimiter=limit=0.94:level=false[a]"
        else:
            mix = "[1:a]volume=0.85[a]"
        invoke(ffmpeg, temp, "-f", "concat", "-safe", "1", "-i", "cuts.txt", *tracks,
               "-filter_complex", mix, "-map", "0:v:0", "-map", "[a]", "-c:v", "copy",
               "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-movflags", "+faststart", "-shortest", "video.mp4")
        (temp / "video.mp4").replace(destination)
    return {"width": WIDTH, "height": HEIGHT, "fps": FPS, "narration": bool(voiced), "seconds": round(sum(frames) / FPS, 1)}

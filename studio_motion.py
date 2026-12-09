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
STUDY_COLORS = {
    "warm": ("#23151d", "#563047", "#ffd085", "#ff9a99"),
    "cool": ("#0c1827", "#213e57", "#83f2db", "#a3bfff"),
    "neutral": ("#18191d", "#383b43", "#f5f1dd", "#b7bbc9"),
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


def reaction_art(draw, visual, colors):
    _, ink, surface, accent, second = colors
    for i, x in enumerate((340, 666)):
        changed = i == 1 and visual in {"after", "result"}
        shade = accent if changed and visual == "result" else second
        draw.ellipse((x - 141, 729, x + 141, 1011), fill=surface, outline=shade, width=6)
        for side in (-1, 1):
            eye = x + side * 43
            draw.ellipse((eye - 15, 853, eye + 15, 879), fill=shade)
            draw.ellipse((eye - 7, 855, eye + 5, 872), fill=ink)
            lift = 29 if changed and side == -1 else 0
            draw.line((eye - 20, 838 - lift, eye + 18, 834 - lift), fill=shade, width=8)
        draw.arc((x - 39, 873, x + 39, 927), 12, 168, fill=shade, width=7)
        if changed and visual == "result":
            draw.ellipse((x - 84, 782, x - 5, 832), outline=accent, width=4)


def route(draw, category, visual, colors, font, theme):
    _, ink, surface, accent, second = colors
    x0, y0, x1, y1 = 84, 637, 918, 1156
    draw.rounded_rectangle((x0, y0, x1, y1), radius=52, fill=ink, outline=surface, width=5)
    for x in range(x0 + 34, x1 - 17, 55):
        for y in range(y0 + 34, y1 - 16, 55):
            draw.ellipse((x, y, x + 4, y + 4), fill=surface)
    if theme == "dance":
        for i, x in enumerate((322, 688)):
            selected = i == int(visual in {"after", "result"})
            shade = accent if selected else second
            draw.ellipse((x - 40, 737, x + 40, 817), fill=shade)
            draw.line((x, 830, x, 937), fill=shade, width=22)
            draw.line((x - 76, 925, x, 847, x + 83, 762 if selected else 924), fill=shade, width=16)
            draw.line((x - 56, 1015, x, 929, x + 70, 1015), fill=shade, width=18)
            draw.text((x, 1063), "첫 박" if i == 0 else "둘째 박", font=font(42, True), fill=shade, anchor="mm")
    elif theme == "build":
        changed = visual in {"after", "result"}
        blocks = [(294, 909), (441, 909), (441, 762) if changed else (588, 909)]
        for i, (x, y) in enumerate(blocks):
            color = accent if i == 2 else second
            draw.rounded_rectangle((x, y, x + 139, y + 139), radius=12, fill=surface, outline=color, width=7)
            draw.line((x + 22, y + 18, x + 118, y + 18), fill=color, width=3)
    elif theme == "chat":
        draw.rounded_rectangle((163, 741, 626, 875), radius=50, fill=second)
        draw.text((219, 760), "뭐 해?", font=font(62, True), fill=ink)
        draw.rounded_rectangle((402, 931, 833, 1063), radius=50, fill=accent)
        draw.text((462, 951), "일해?" if visual in {"after", "result"} else "일해", font=font(62, True), fill=ink)
    elif theme == "reaction":
        reaction_art(draw, visual, colors)
    elif theme == "wordgame":
        words = ("사과", "나무", "그늘")
        active = {"after": 1, "result": 2}.get(visual, 0)
        for i, (x, word) in enumerate(zip((230, 500, 770), words)):
            shade = accent if i == active else second
            draw.rounded_rectangle((x - 103, 799, x + 103, 973), radius=38, fill=surface, outline=shade, width=5)
            display = word if i <= active else "?"
            draw.text((x, 881), display, font=font(65, True), fill=shade, anchor="mm")
            if i < 2:
                draw.line((x + 110, 885, x + 158, 885), fill=second, width=6)
    elif category == "meme":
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


def illustration(category, visual, colors, font, theme):
    _, ink, surface, accent, _ = colors
    base = ImageOps.colorize(Image.linear_gradient("L").resize((WIDTH, HEIGHT)), ink, surface)
    draw = ImageDraw.Draw(base)
    for x in range(24, WIDTH * 2, 105):
        draw.line((x, 0, x - HEIGHT // 3, HEIGHT), fill=ink, width=1)
    draw.rounded_rectangle((36, 154, 48, 670), radius=6, fill=accent)
    draw.arc((703, -167, 1237, 367), 0, 330, fill=surface, width=2)
    route(draw, category, visual, colors, font, theme)
    return base


def captions(video, scene, index, count, font, colors):
    source = video.get("shortSource") or {}
    label, ink, surface, accent, second = colors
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
    return overlay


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
    plan = video.get("productionPlan")
    if plan:
        seconds = plan["targetSeconds"]
        if voiced:
            # Speech stays intact. A tighter edit shortens the pauses between cuts.
            spoken = [len(clip) / rate for clip in clips]
        else:
            spoken = [max(1.4, len(scene["text"]) / 9.5) for scene in scenes]
        gap = max(0.16, min(1.1, (seconds - sum(spoken)) / len(scenes)))
        durations = [max(1.6, length + gap) for length in spoken]
    frames = [math.ceil(duration * FPS) for duration in durations]
    source = video.get("shortSource") or {}
    category = source.get("category", "studio")
    colors = PALETTES.get(category, PALETTES["studio"])
    if plan and (palette := STUDY_COLORS.get(plan.get("palette"))):
        colors = (colors[0], *palette)
    theme = video.get("storyTheme")
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        temp = Path(directory)
        playlist = []
        for index, (scene, count) in enumerate(zip(scenes, frames)):
            visual = scene.get("visual", ("before" if index % 2 == 0 else "after"))
            art = illustration(category, visual, colors, font, theme)
            caption = captions(video, scene, index, len(scenes), font, colors)
            art.save(temp / "art.png", compress_level=2)
            caption.save(temp / "caption.png", compress_level=2)
            clip = f"cut-{index}.mp4"
            # Move the illustration while the text layer stays sharp and inside the mobile safe area.
            scale = f"1.01+0.055*(1-exp(-on/12))+0.035*on/{max(1, count-1)}"
            motion = (f"zoompan=z='{scale}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':"
                      f"d={count}:s={WIDTH}x{HEIGHT}:fps={FPS}")
            inputs = ["-i", "art.png", "-i", "caption.png"]
            animation = f"[0:v]{motion}[art];"
            if plan and visual in {"after", "result"}:
                illustration(category, "before", colors, font, theme).save(temp / "before.png", compress_level=2)
                inputs += ["-i", "before.png"]
                transition = "wipeleft" if plan["style"] == "comparison" else "fade"
                offset = min(0.95, count / FPS * 0.24)
                animation = (f"[2:v]{motion}[before];[0:v]{motion}[after];"
                             f"[before][after]xfade=transition={transition}:duration=0.25:offset={offset:.3f}[art];")
            animation += "[art][1:v]overlay=eof_action=repeat,format=yuv420p[out]"
            invoke(ffmpeg, temp, *inputs, "-filter_complex_threads", "2",
                   "-filter_complex", animation, "-map", "[out]", "-frames:v", str(count), "-an",
                   "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "20", clip)
            playlist.append(f"file '{clip}'")
        (temp / "cuts.txt").write_text("\n".join(playlist) + "\n", encoding="ascii")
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

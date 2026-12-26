"""Create a website review that shows the complete front page in both breakpoints."""
import base64
import math
import subprocess
from pathlib import Path
from PIL import Image
import imageio_ffmpeg

if __package__:
    from . import music
else:
    import music

FPS=60
MAX_BYTES=6200000


def duration_for(measures):
    travel=max(s/h-1 for w,h,s in measures)
    return min(32,max(10,2*math.ceil((1+travel*2.25)/2)))


def scroll(duration):
    # Integral of a trapezoidal velocity curve. One continuous pass,
    # accelerating for 0.4 s at each end, no intermediate holds.
    t=f"clip(t-0.25,0,{duration-0.5})"
    span=duration-0.5
    return (f"if(lt({t},0.4),pow({t},2)/0.8,"
            f"if(gt({t},{span-0.4}),{span-0.4}-pow({span}-{t},2)/0.8,"
            f"{t}-0.2))/{span-0.4}")


def frame(browser,folder,background=5):
    page=browser.new_page(viewport=dict(width=1280,height=720))
    try:
        page.set_content(Path(__file__).with_name("frame.html").read_text(encoding="utf8"))
        plate=Path(__file__).with_name("backgrounds")/f"{background}.webp"
        data=base64.b64encode(plate.read_bytes()).decode("ascii")
        page.evaluate("""async url => {
            const img = new Image()
            img.src = url
            await img.decode()
            document.body.style.background = 'url(' + url + ') center/cover'
        }""","data:image/webp;base64,"+data)
        page.screenshot(path=str(folder/"base.png"))
    finally:
        page.close()


def encode(folder,host,day,niche,earlier,soundtrack=None):
    paths=[folder/n for n in ("base.png","desktop.jpg","mobile.jpg")]
    measures=[]
    for path,width,height in zip(paths[1:],(852,250),(494,540)):
        with Image.open(path) as im:
            scaled=2*int(im.height*width/im.width/2)
        if scaled<height*1.45:
            raise ValueError("Short page")
        measures.append((width,height,scaled))
    duration=duration_for(measures)
    graph=[f"[0:v]format=yuv444p,loop=loop=-1:size=1:start=0,setpts=N/{FPS}/TB[back]"]
    y=scroll(duration)
    for i,(w,h,s) in enumerate(measures,1):
        graph.append(f"[{i}:v]scale={w}:{s}:flags=lanczos,format=yuv444p,loop=loop=-1:size=1:start=0,"
                     f"setpts=N/{FPS}/TB,crop={w}:{h}:0:'round({s-h}*({y}))'[v{i}]")
    graph.extend(["[back][v1]overlay=76:106:format=yuv444[desktop]",
                  "[desktop][v2]overlay=994:78:format=yuv444,format=yuv420p,setsar=1[out]"])
    args=[imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-y","-filter_complex_threads","2"]
    for p in paths:
        args.extend(["-framerate",str(FPS),"-i",str(p)])
    audio=soundtrack if soundtrack is not None else music.select(day,len(earlier))
    audio_args=["-an"]
    if audio is not None:
        source=music.local_file(audio)
        args.extend(["-protocol_whitelist","file","-stream_loop","-1","-i",str(source)])
        mix=f"loudnorm=I=-15.5:TP=-3:LRA=7,afade=t=in:d=0.015,afade=t=out:st={duration-0.65}:d=0.65"
        audio_args=["-map","3:a:0","-af",mix,"-ar","48000","-c:a","aac","-b:a","160k"]
    target=folder/"review.mp4"
    for quality in (21,25,28):
        subprocess.run(args+["-filter_complex",";".join(graph),"-map","[out]",*audio_args,"-t",str(duration),
            "-c:v","libx264","-threads","3","-preset","veryfast","-crf",str(quality),
            "-pix_fmt","yuv420p","-movflags","+faststart",str(target)],check=True,timeout=240)
        if target.stat().st_size<=MAX_BYTES:
            return target,duration
    raise ValueError("Video exceeds daily preview allocation")

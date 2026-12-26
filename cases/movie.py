"""Create a scored video that shows the complete front page in both breakpoints."""
import math
import subprocess
from pathlib import Path
from PIL import Image
import imageio_ffmpeg

if __package__:
    from . import music
else:
    import music

FPS=24
MAX_BYTES=6200000


def frame(browser,folder):
    page=browser.new_page(viewport=dict(width=1280,height=720))
    try:
        page.set_content(Path(__file__).with_name("frame.html").read_text(encoding="utf8"))
        page.screenshot(path=str(folder/"base.png"))
    finally:
        page.close()


def encode(folder,host,day,niche,earlier):
    paths=[folder/n for n in ("base.png","desktop.jpg","mobile.jpg")]
    measures=[]
    for path,width,height in zip(paths[1:],(852,250),(494,540)):
        with Image.open(path) as im:
            scaled=2*int(im.height*width/im.width/2)
        if scaled<height*1.45:
            raise ValueError("Short page")
        measures.append((width,height,scaled))
    steps=min(13,max(4,math.ceil(max(s/h for w,h,s in measures)-1)))
    duration=4+steps*5
    graph=["[0:v]format=yuv420p,loop=loop=-1:size=1:start=0,setpts=N/24/TB[back]"]
    for i,(w,h,s) in enumerate(measures,1):
        t=f"(t-{1.8+i*0.12})"
        ease=f"(1-cos(PI*min(mod({t},5)/3.9,1)))/2"
        y=f"if(lte({t},0),0,if(gte({t},{steps*5}),1,(floor({t}/5)+{ease})/{steps}))"
        graph.append(f"[{i}:v]scale={w}:{s}:flags=lanczos,format=yuv420p,loop=loop=-1:size=1:start=0,"
                     f"setpts=N/24/TB,crop={w}:{h}:0:'{s-h}*{y}'[v{i}]")
    graph.extend(["[back][v1]overlay=76:106:format=yuv420[desktop]",
                  "[desktop][v2]overlay=994:78:format=yuv420,setsar=1[out]"])
    args=[imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-y","-filter_complex_threads","2"]
    for p in paths:
        args.extend(["-framerate",str(FPS),"-i",str(p)])
    audio=folder/"score.wav"
    music.score(audio,duration,host,day,niche,earlier)
    args.extend(["-i",str(audio)])
    mix=f"loudnorm=I=-15.5:TP=-3:LRA=7,afade=t=in:d=0.015,afade=t=out:st={duration-1.1}:d=1.1"
    target=folder/"review.mp4"
    for quality in (21,25,28):
        subprocess.run(args+["-filter_complex",";".join(graph),"-map","[out]","-map","3:a:0","-t",str(duration),
            "-af",mix,"-ar","48000","-c:a","aac","-b:a","128k","-c:v","libx264","-threads","3","-preset","veryfast","-crf",str(quality),
            "-pix_fmt","yuv420p","-movflags","+faststart",str(target)],check=True,timeout=240)
        if target.stat().st_size<=MAX_BYTES:
            return target,duration
    raise ValueError("Video exceeds daily preview allocation")

"""Create short original synthetic audio, never use the production music library."""
import argparse,subprocess
from pathlib import Path
def run(*args):subprocess.run(['ffmpeg','-nostdin','-v','error',*map(str,args)],check=True,timeout=60)
def main():
 p=argparse.ArgumentParser();p.add_argument('destination',type=Path);a=p.parse_args();a.destination.mkdir(parents=True,exist_ok=True)
 for i,(freq,duration,color) in enumerate(((220,24,'0xa12636'),(330,31,'0x4a387d'),(440,37,'0x996124'))):
  cover=a.destination/f'cover-{i}.png'
  run('-f','lavfi','-i',f'color=c={color}:s=600x600','-frames:v','1','-threads','1',cover)
  audio=f'aevalsrc=0.07*sin(2*PI*{freq}*t)+0.04*sin(2*PI*{freq*1.5}*t)|0.07*sin(2*PI*{freq}*t)+0.04*sin(2*PI*{freq*2}*t):s=44100:d={duration}'
  ext='flac' if i==0 else 'mp3';codec=['-c:a','flac'] if i==0 else ['-c:a','libmp3lame','-b:a','320k']
  run('-f','lavfi','-i',audio,'-i',cover,'-map','0:a','-map','1:v','-disposition:v','attached_pic',*codec,'-c:v','png','-metadata',f'artist=VachaCast Test {i+1}','-metadata',f'title=Synthetic chord {freq} Hz','-metadata','album=Engine laboratory',a.destination/f'test-{i}.{ext}')
 source=a.destination/'test-1.mp3'
 for name,options in [('invalid-192.mp3',['-b:a','192k']),('invalid-vbr.mp3',['-q:a','2'])]:
  run('-i',source,'-map','0:a','-c:a','libmp3lame',*options,a.destination/name)
 (a.destination/'invalid-truncated.mp3').write_bytes(source.read_bytes()[:-80])
 print('Created three tagged audio fixtures with cover art and three invalid MP3 files.')
if __name__=='__main__':main()

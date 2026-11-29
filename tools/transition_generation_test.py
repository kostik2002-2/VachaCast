"""Offline crossfade experiment, never an engine/station update.

Read immutable MP3 copies from a private manifest. Each fresh render reopens the
same sources. A separate negative control deliberately re-encodes prior output.
Music, source metadata and audition pages must stay outside Git.
"""
import argparse,datetime,hashlib,html,json,math,subprocess,time
from pathlib import Path
import numpy as np

RATE=44100
SECONDS=12
START=30

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--manifest',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--runs',type=int,default=10)
    ap.add_argument('--ffmpeg',default='ffmpeg')
    a=ap.parse_args();assert 2<=a.runs<=25
    manifest=json.loads(a.manifest.read_text(encoding='utf8'))
    rows=manifest['sources'];assert len(rows)==2
    sources=[Path(r['local_path']).resolve() for r in rows]
    assert len(set(sources))==2 and all(p.is_file() and not p.is_symlink() for p in sources)
    out=a.output.resolve()
    assert all(not p.is_relative_to(out) and out!=p.parent for p in sources),'Output overlaps immutable sources'
    out.mkdir(parents=True,exist_ok=False)
    before=[sha(p) for p in sources];assert before==[r['sha256'] for r in rows]
    log=(out/'ffmpeg.log').open('w',encoding='utf8');commands=[];began=time.monotonic()
    def run(args):
        cmd=[a.ffmpeg,'-nostdin','-hide_banner','-v','error','-xerror','-filter_complex_threads','1','-n',*map(str,args)]
        commands.append(cmd);r=subprocess.run(cmd,capture_output=True,timeout=90)
        log.write(r.stderr.decode('utf8','replace'));log.flush()
        assert r.returncode==0,r.stderr.decode('utf8','replace')[-2000:]
        return r.stdout
    def input_args(path):return ['-ss',str(START),'-t',str(SECONDS),'-i',str(path)]
    def encode_args():return ['-map_metadata','-1','-vn','-sn','-dn','-c:a','libmp3lame','-b:a','320k','-ar',str(RATE),'-ac','2','-threads','1','-write_xing','1']
    def decode(path):
        raw=run(['-i',path,'-map','0:a:0','-vn','-ar',RATE,'-ac','2','-f','f32le','pipe:1'])
        return np.frombuffer(raw,dtype='<f4').reshape(-1,2)
    def stats(reference,value):
        assert reference.shape==value.shape,(reference.shape,value.shape)
        x=reference.astype(np.float64);y=value.astype(np.float64);delta=x-y
        power=float(np.mean(x*x));mse=float(np.mean(delta*delta))
        return {'samples_per_channel':len(x),'snr_db':round(10*math.log10(power/mse),3) if mse else None,
                'error_rms_dbfs':round(10*math.log10(mse),3) if mse else None,
                'decoded_sample_peak':round(float(np.max(np.abs(y))),6),
                'decoded_pcm_sha256':hashlib.sha256(value.tobytes()).hexdigest()}
    try:
        version=subprocess.run([a.ffmpeg,'-version'],capture_output=True,text=True,check=True).stdout.splitlines()[0]
        clips=[]
        for source in sources:
            raw=run([*input_args(source),'-map','0:a:0','-vn','-ar',RATE,'-ac','2','-f','f32le','pipe:1'])
            clip=np.frombuffer(raw,dtype='<f4').reshape(-1,2);assert len(clip)==RATE*SECONDS
            clips.append(clip)
        peak=max(float(np.max(np.abs(x))) for x in clips)
        gain=min(1.,.70/peak) if peak else 1.
        # The same fixed headroom is applied to both comparison branches. No limiter.
        graph=(f'[0:a:0]aformat=sample_fmts=fltp:sample_rates={RATE}:channel_layouts=stereo,atrim=end_sample={RATE*SECONDS},asetpts=PTS-STARTPTS,volume={gain:.12f}[a];'
               f'[1:a:0]aformat=sample_fmts=fltp:sample_rates={RATE}:channel_layouts=stereo,atrim=end_sample={RATE*SECONDS},asetpts=PTS-STARTPTS,volume={gain:.12f}[b];'
               '[a][b]acrossfade=d={fade}:c1=tri:c2=tri[out]')
        def render(inputs,path,fade=2,pcm=False):
            if tuple(Path(p).resolve() for p in inputs)!=tuple(sources):
                raise ValueError('Fresh rendering accepts only original manifest sources; rendered output cannot feed it')
            assert path.resolve().is_relative_to(out)
            assert [sha(p) for p in sources]==before
            inputs_args=[*input_args(inputs[0]),*input_args(inputs[1])]
            codec=['-c:a','pcm_f32le','-ar',str(RATE),'-ac','2'] if pcm else encode_args()
            run([*inputs_args,'-filter_complex',graph.replace('{fade}',str(fade)),'-map','[out]',*codec,path])
        reference=out/'transition-reference.wav';render(sources,reference,pcm=True)
        ref=decode(reference);assert len(ref)==RATE*(2*SECONDS-2)
        repeats=[];checks=[]
        for i in range(1,a.runs+1):
            dest=out/f'fresh-{i:02}.mp3';render(sources,dest)
            value=decode(dest);assert np.isfinite(value).all() and float(np.max(np.abs(value)))<1
            repeats.append(dest);checks.append({'run':i,'mp3_sha256':sha(dest),**stats(ref,value)})
        assert len({r['mp3_sha256'] for r in checks})==1,'Repeated fresh renders differ'
        assert len({r['decoded_pcm_sha256'] for r in checks})==1,'Fresh decoded output changed'
        blocked=False
        try:render([repeats[0],sources[1]],out/'forbidden-feedback.mp3')
        except ValueError:blocked=True
        assert blocked and not (out/'forbidden-feedback.mp3').exists()
        negative=[];prior=repeats[0]
        for generation in range(2,a.runs+1):
            dest=out/f'feedback-generation-{generation:02}.mp3'
            run(['-i',prior,'-map','0:a:0',*encode_args(),dest]);value=decode(dest)
            negative.append({'generation':generation,'mp3_sha256':sha(dest),**stats(ref,value)})
            prior=dest
        assert sha(prior)!=sha(repeats[0]) and negative[-1]['decoded_pcm_sha256']!=checks[0]['decoded_pcm_sha256']
        variants=[]
        for fade in [.5,4]:
            dest=out/f'crossfade-{fade:g}s.mp3';render(sources,dest,fade=fade)
            value=decode(dest);assert len(value)==int(RATE*(2*SECONDS-fade))
            assert np.isfinite(value).all() and float(np.max(np.abs(value)))<1
            variants.append({'fade_seconds':fade,'file':dest.name,'samples':len(value)})
        single=[]
        for index,source in enumerate(sources,1):
            original=out/f'track-{index}-reference.wav';encoded=out/f'track-{index}-one-pass.mp3';decoded=out/f'track-{index}-one-pass.wav'
            run([*input_args(source),'-map','0:a:0','-af',f'volume={gain:.12f}','-vn','-c:a','pcm_f32le','-ar',RATE,'-ac','2',original])
            run([*input_args(source),'-map','0:a:0','-af',f'volume={gain:.12f}',*encode_args(),encoded])
            run(['-i',encoded,'-map','0:a:0','-c:a','pcm_f32le',decoded])
            single.append({'sample':index,**stats(decode(original),decode(encoded))})
        after=[sha(p) for p in sources];assert after==before
        report={'passed':True,'scope':'offline prototype only; not installed into the engine','ffmpeg':version,
                'fresh_runs':a.runs,'source_files_unchanged':True,'identical_fresh_mp3':True,'identical_fresh_decoded_pcm':True,
                'rendered_output_as_source_rejected':blocked,'clip_start_seconds':START,'clip_seconds':SECONDS,
                'fade_seconds':2,'fade_curve':'linear amplitude (tri/tri)','common_headroom_gain':gain,
                'comparison_reference':'decoded source PCM with identical trim, headroom and crossfade; not the lossless recording master',
                'fresh':checks,'feedback_negative_control':negative,'single_pass_comparisons':single,'variants':variants,
                'source_file_sha256_before':before,'source_file_sha256_after':after,
                'elapsed_seconds':round(time.monotonic()-began,3),
                'limits':['Numerical SNR/error are not perceptual quality percentages or proof of inaudibility.',
                          'Only these two12-second excerpts and this FFmpeg build were measured.',
                          'No continuous station mixer, scheduler, pause/resume or live HLS integration tested here.',
                          'Source PCM decoding, one extra MP3 encoding and correct mixing can change the outgoing audio; fresh renders do not remove that one-generation difference.']}
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        (out/'commands.json').write_text(json.dumps(commands,ensure_ascii=False,indent=2),encoding='utf8')
        sections=[]
        for i,row in enumerate(rows,1):
            title=html.escape(row['artist']+' — '+row['title'])
            sections.append(f'<section><h2>{i}. {title}</h2><p>Один и тот же фрагмент, одинаковый уровень.</p><div class="pair"><div><h3>A · До дополнительного MP3-сжатия</h3><audio controls preload="metadata" src="track-{i}-reference.wav"></audio></div><div><h3>B · После одного MP3 320</h3><audio controls preload="metadata" src="track-{i}-one-pass.wav"></audio></div></div></section>')
        page='''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>VachaCast · проверка переходов</title><style>*{box-sizing:border-box}body{font:16px/1.5 system-ui;background:#f5f6f8;color:#20242b;margin:0}main{max-width:1060px;margin:auto;padding:32px 20px}h1{font-size:28px}h2{font-size:20px}h3{font-size:15px}section{padding:24px;margin:22px 0;border:1px solid #dfe3e8;border-radius:14px;background:white}.pair{display:grid;grid-template-columns:1fr 1fr;gap:24px}audio{width:100%}.note{color:#647084}@media(max-width:700px){.pair{grid-template-columns:1fr}}</style><main><h1>VachaCast · проверка переходов</h1><p>Лабораторный пример. В рабочем эфире переходы пока не включены.</p><p class="note">A и B сохранены в WAV для сравнения. Дополнительное MP3-сжатие уже учтено в B. Во время воспроизведения другого примера предыдущий останавливается.</p>'''+''.join(sections)+f'''<section><h2>Переход между фрагментами · 2 секунды</h2><div class="pair"><div><h3>Эталон смешивания без MP3-сжатия</h3><audio controls preload="metadata" src="transition-reference.wav"></audio></div><div><h3>Выход MP3 320 · один проход</h3><audio controls preload="metadata" src="fresh-01.mp3"></audio></div></div><p class="note">Линейное наложение с одинаковым уровнем в обеих ветках сравнения.</p></section><section><h2>Характер перехода</h2><h3>Короткий · 0,5 секунды</h3><audio controls preload="metadata" src="crossfade-0.5s.mp3"></audio><h3>Длинный · 4 секунды</h3><audio controls preload="metadata" src="crossfade-4s.mp3"></audio></section><section><h2>Контроль ошибочной схемы</h2><p>Здесь результат {a.runs} раз последовательно прошёл MP3-кодирование. В рабочую схему такой результат возвращать нельзя.</p><audio controls preload="metadata" src="feedback-generation-{a.runs:02}.mp3"></audio></section><section><h2>Результат проверки</h2><p>{a.runs} независимых запусков от исходников дали одинаковые MP3 и декодированные PCM. Исходники не изменились. Отличие одного повторного сжатия от эталона остаётся; эти проверки не доказывают его неслышимость.</p></section></main><script>for(const player of document.querySelectorAll('audio'))player.addEventListener('play',()=>{{for(const other of document.querySelectorAll('audio'))if(other!==player)other.pause();}});</script></html>'''
        (out/'listen.html').write_text(page,encoding='utf8')
        print(json.dumps({'passed':True,'output':str(out),'fresh_runs':a.runs,'source_files_unchanged':True,'identical_fresh_mp3':True,'identical_fresh_decoded_pcm':True,'single_pass_comparisons':single,'fresh_mix_snr_db':checks[0]['snr_db'],'feedback_last_snr_db':negative[-1]['snr_db'],'seconds':report['elapsed_seconds']},ensure_ascii=False))
    finally:log.close()
if __name__=='__main__':main()

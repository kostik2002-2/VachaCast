const assert=require('node:assert/strict');
const {parseTimeline,selectCue}=require('./playback-view.js');
const song={id:'a'.repeat(64),title:'Проверка',artist:'Группа',album:'Album',art:'/covers/'+'a'.repeat(64)+'.webp'};
const event={play_id:12,played_at:100,duration:31,offset_seconds:0,elapsed_seconds:12,song};
function tag(value){
 const owner=Buffer.from('org.vachacast.timeline.v1\0');
 const payload=Buffer.concat([owner,Buffer.from(JSON.stringify(value))]);
 const frame=Buffer.alloc(10);frame.write('PRIV');frame.writeUInt32BE(payload.length,4);
 const size=payload.length+10,header=Buffer.from([73,68,51,3,0,0,(size>>21)&127,(size>>14)&127,(size>>7)&127,size&127]);
 return Buffer.concat([header,frame,payload]);
}
const valid={schema_version:1,events:[event,{...event,play_id:13,offset_seconds:3,elapsed_seconds:0}]};
assert.equal(parseTimeline(tag(valid)).events[0].song.title,'Проверка');
assert.equal(parseTimeline(tag({...valid,schema_version:2})),null);
assert.equal(parseTimeline(tag(valid).subarray(0,20)),null);
assert.equal(parseTimeline(tag({schema_version:1,events:[{...event,offset_seconds:-1}]})),null);
const cues=[{...event,time:10},{...event,play_id:13,elapsed_seconds:0,time:13}];
assert.equal(selectCue(cues,9),null);
assert.equal(selectCue(cues,12.5).elapsed,14.5);
assert.equal(selectCue(cues,13).play_id,13);
assert.equal(selectCue(cues,13).elapsed,0);
assert.equal(selectCue(cues,12).play_id,12); // Seek backwards restores the earlier play.
console.log('PASS: ID3 validation, UTF-8, exact boundary, elapsed time and backwards seek');

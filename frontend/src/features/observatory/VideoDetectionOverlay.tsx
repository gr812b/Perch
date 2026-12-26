import { useEffect, useState } from 'react';
import type { RefObject } from 'react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';

type Sample=components['schemas']['TrackSample'];
type Track=components['schemas']['VideoTrack'];

export function boxAt(samples:Sample[],at:number){
  if(!samples.length)return undefined;
  let lo=0,hi=samples.length;
  while(lo<hi){const mid=(lo+hi)>>1;if(samples[mid].offset<at)lo=mid+1;else hi=mid;}
  const left=samples[lo-1],right=samples[lo];
  if(left&&right&&left.segment===right.segment&&right.offset-left.offset<=.75&&at>left.offset&&at<right.offset){
    const f=(at-left.offset)/(right.offset-left.offset);
    return {box:left.box.map((v,i)=>v+(right.box[i]-v)*f),estimated:true};
  }
  const nearest=(!left?right:!right?left:at-left.offset<=right.offset-at?left:right);
  return nearest&&Math.abs(at-nearest.offset)<=.25?nearest:undefined;
}

export function VideoDetectionOverlay({oid,preserved,video,stage,position,duration,ready,onUnauthorized}:{
  oid:number;preserved:boolean;video:RefObject<HTMLVideoElement|null>;stage:RefObject<HTMLDivElement|null>;position:number;duration:number;ready:boolean;onUnauthorized:()=>void;
}){
  const [track,setTrack]=useState<Track>();
  const [error,setError]=useState(false);
  const [geometry,setGeometry]=useState<{left:number;top:number;width:number;height:number}>();
  useEffect(()=>{
    let active=true;const controller=new AbortController();
    void api.GET('/api/journal/{oid}/video-track',{params:{path:{oid},query:{preserved}},signal:controller.signal}).then(r=>{
      if(!active)return;if(r.response.status===401){onUnauthorized();return;}if(!r.data)throw Error();setTrack(r.data);
    }).catch(()=>{if(active)setError(true);});
    return()=>{active=false;controller.abort();};
  },[oid,preserved,onUnauthorized]);
  useEffect(()=>{
    const v=video.current,host=stage.current;if(!v||!host)return;
    function resize(){
      if(!v!.videoWidth||!v!.videoHeight)return;
      const rect=v!.getBoundingClientRect(),parent=host!.getBoundingClientRect();
      const scale=Math.min(rect.width/v!.videoWidth,rect.height/v!.videoHeight);
      const width=v!.videoWidth*scale,height=v!.videoHeight*scale;
      setGeometry({left:rect.left-parent.left+(rect.width-width)/2,top:rect.top-parent.top+(rect.height-height)/2,width,height});
    }
    resize();const observer=typeof ResizeObserver!=='undefined'?new ResizeObserver(resize):undefined;observer?.observe(v);observer?.observe(host);
    v.addEventListener('loadedmetadata',resize);v.addEventListener('resize',resize);
    return()=>{observer?.disconnect();v.removeEventListener('loadedmetadata',resize);v.removeEventListener('resize',resize);};
  },[video,stage]);
  const aligned=track?.duration!=null&&duration>0&&Math.abs(duration-track.duration)<=.5;
  const sample=ready&&aligned&&track?boxAt(track.samples??[],position):undefined;
  const message=error?'Tracking unavailable':!track?'Loading tracking…':track.reason??(!aligned&&duration>0?'Box unavailable: video timing differs from recorder data':!ready?'Waiting for frame':sample?sample.estimated?'Estimated box':'Detection box':'No bird position recorded at this point');
  return <div className="video-detection-overlay" aria-label={message}>
    {geometry&&sample&&<svg className="video-detection-svg" style={geometry} viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true"><rect x={sample.box[0]*1000} y={sample.box[1]*1000} width={sample.box[2]*1000} height={sample.box[3]*1000} fill="none" stroke="#80e0b9" strokeWidth="2" vectorEffect="non-scaling-stroke" strokeDasharray={sample.estimated?'5 3':undefined}/></svg>}
    <span className="video-detection-message">{message}</span>
  </div>;
}

import { useEffect, useRef } from 'react';
import type { RefObject } from 'react';

/**
 * Attach a single native video element to its source. HLS seeks fetch only the
 * needed media segments; preserved MP4s have genuine HTTP byte-range support.
 * No full-clip Blob, offscreen decoder, or programmatic playhead resets.
 */
export function useRecordingSource(
  video: RefObject<HTMLVideoElement | null>, base: string, enabled: boolean,
  preserved: boolean, attempt: number, onError: () => void, onUnauthorized: () => void, quality: 'original'|'hd'|'sd' = 'original',
) {
  const callbacks=useRef({onError,onUnauthorized});
  callbacks.current={onError,onUnauthorized};
  useEffect(()=>{
    const element=video.current;
    if(!element||!enabled)return;
    let cancelled=false;
    let dispose=()=>{};
    const fail=()=>{if(!cancelled)callbacks.current.onError();};
    if(quality!=='original'){
      element.src=base+'/rendition?quality='+quality+'&preserved='+preserved;
    }else if(preserved){
      element.src=base+'/clip';
    }else{
      const url=base+'/vod/index.m3u8';
      if(element.canPlayType('application/vnd.apple.mpegurl')){
        element.src=url;
      }else{
        // Keep the HLS library out of the initial Home bundle.
        void import('hls.js').then(({default:Hls})=>{
          if(cancelled)return;
          if(!Hls.isSupported()){fail();return;}
          const hls=new Hls({autoStartLoad:true, maxBufferLength:20, maxMaxBufferLength:40,
            backBufferLength:30, maxBufferSize:32*1024*1024, enableWorker:true});
          dispose=()=>hls.destroy();
          hls.on(Hls.Events.ERROR,(_event,data)=>{
            if(data.response?.code===401){callbacks.current.onUnauthorized();return;}
            if(data.fatal)fail();
          });
          hls.loadSource(url);
          hls.attachMedia(element);
        }).catch(fail);
      }
    }
    return ()=>{
      cancelled=true;dispose();
      element.removeAttribute('src');
      // Release media buffers and cancel outstanding requests on close/retry.
      element.load();
    };
  },[video,base,enabled,preserved,attempt,quality]);
}

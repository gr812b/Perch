import { useEffect, useState } from 'react';
import { ActionIcon, Group, Tooltip } from '@mantine/core';
import { IconDownload, IconHeart, IconMaximize, IconShare2 } from '@tabler/icons-react';

export function mediaFilename(title:string, timestamp:number, extension:string, suffix=''){
  const slug=title.normalize('NFKD').replace(/[^a-zA-Z0-9]+/g,'-').replace(/^-|-$/g,'').slice(0,70)||'Bird';
  const date=new Date(timestamp*1000).toISOString().slice(0,19).replace(/:/g,'-');
  return slug+'-'+date+(suffix?'-'+suffix:'')+'.'+extension;
}
export function downloadBlob(blob:Blob,name:string){
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');a.href=url;a.download=name;
  document.body.appendChild(a);a.click();a.remove();
  window.setTimeout(()=>URL.revokeObjectURL(url),30000);
}
export async function readMedia(src:string){
  const r=await fetch(src,{credentials:'same-origin'});
  if(!r.ok)throw Error('Media unavailable');
  return r.blob();
}
export async function exportPhoto(blob:Blob,title:string,stamp:number,share:boolean,suffix=''){
  const ext=blob.type==='image/png'?'png':blob.type==='video/mp4'?'mp4':'jpg';
  const file=new File([blob],mediaFilename(title,stamp,ext,suffix),{type:blob.type});
  if(share&&navigator.share&&navigator.canShare?.({files:[file]})){
    try{await navigator.share({files:[file]});return;}catch(e){
      if(e instanceof DOMException&&e.name==='AbortError')return;
    }
  }
  downloadBlob(file,file.name);
}
export function MediaToolbar({hearted,onHeart,onDownload,onShare,onFullscreen,busy=false,disabled=false,allowShare=true,fullscreenDisabled=disabled,hideFullscreen=false}:{
  hearted?:boolean;onHeart?:()=>void;onDownload:()=>void;onShare:()=>void;onFullscreen:()=>void;busy?:boolean;disabled?:boolean;allowShare?:boolean;fullscreenDisabled?:boolean;hideFullscreen?:boolean;
}){
  const [shareLabel,setShareLabel]=useState('Share');
  useEffect(()=>{if(!navigator.share)setShareLabel('Share (download file)');},[]);
  return <Group gap={4} wrap="nowrap" className="media-toolbar">
    {onHeart&&<Tooltip label={hearted?'Remove from gallery':'Save to gallery'}><ActionIcon variant="subtle" color={hearted?'pink':'gray'} aria-label={hearted?'Remove from gallery':'Save to gallery'} disabled={disabled||busy} onClick={onHeart}><IconHeart size={20} fill={hearted?'currentColor':'none'}/></ActionIcon></Tooltip>}
    <Tooltip label="Download"><ActionIcon variant="subtle" color="gray" aria-label="Download" disabled={disabled||busy} onClick={onDownload}><IconDownload size={20}/></ActionIcon></Tooltip>
    <Tooltip label={allowShare?shareLabel:'Sharing disabled for replay footage'}><ActionIcon variant="subtle" color="gray" aria-label="Share" disabled={disabled||busy||!allowShare} onClick={onShare}><IconShare2 size={20}/></ActionIcon></Tooltip>
    {!hideFullscreen&&<Tooltip label="Fullscreen"><ActionIcon variant="subtle" color="gray" aria-label="Fullscreen" disabled={fullscreenDisabled} onClick={onFullscreen}><IconMaximize size={20}/></ActionIcon></Tooltip>}
  </Group>;
}
export async function expandMedia(element:HTMLElement|null){
  if(!element)return false;
  try{if(document.fullscreenElement){await document.exitFullscreen();return true;}if(element.requestFullscreen){await element.requestFullscreen();return true;}}catch{/* use in-app viewer */}
  return false;
}

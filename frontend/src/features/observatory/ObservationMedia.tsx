import { useState } from 'react';
import { IconPhoto } from '@tabler/icons-react';
import type { components } from '../../api/generated/schema';

export type Observation = components['schemas']['Observation'];
export const observationTitle = (item: Observation) => item.title || (item.review_status==='not_a_bird'?'Not a bird':item.species || 'Unknown bird');
export const observationDate = (seconds: number) => new Date(seconds * 1000).toLocaleString();
export function durationLabel(item: Observation) {
  if (item.start == null || item.end == null) return '—';
  const seconds = Math.max(0, Math.round(item.end - item.start));
  return seconds >= 60 ? Math.floor(seconds / 60) + 'm ' + seconds % 60 + 's' : seconds + 's';
}
export function thumbnailUrl(item: Observation) {
  const base = '/api/journal/' + item.id;
  return item.photo_version ? base + '/photo?thumbnail=true&v=' + item.photo_version
    : item.preserved_frame ? base + '/frame'
    : base + '/snapshot?height=240&bbox=false';
}
export function ObservationThumbnail({item}: {item: Observation}) {
  const [failed, setFailed] = useState(false);
  return <div className="observation-thumbnail">
    {failed || !(item.photo_version || item.has_frame || item.preserved_frame)
      ? <div className="thumbnail-empty" aria-label="Photo unavailable"><IconPhoto size={20} stroke={1.5}/></div>
      : <img src={thumbnailUrl(item)} alt={observationTitle(item)} loading="lazy" fetchPriority="low" onError={() => setFailed(true)}/>}
  </div>;
}

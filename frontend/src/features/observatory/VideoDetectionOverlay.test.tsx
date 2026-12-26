import { expect, test } from 'vitest';
import { boxAt } from './VideoDetectionOverlay';

test('tracking follows timestamped evidence without filling large gaps',()=>{
  const samples=[{offset:1,box:[.1,.1,.2,.2] as [number,number,number,number],estimated:false,segment:0},
    {offset:1.5,box:[.2,.2,.2,.2] as [number,number,number,number],estimated:false,segment:0},
    {offset:8,box:[.6,.6,.2,.2] as [number,number,number,number],estimated:false,segment:0}];
  expect(boxAt(samples,1)).toEqual(samples[0]);
  expect(boxAt(samples,1.25)?.box[0]).toBeCloseTo(.15);
  expect(boxAt(samples,1.25)?.estimated).toBe(true);
  expect(boxAt(samples,3)).toBeUndefined();
  expect(boxAt(samples,8)).toEqual(samples[2]);
  expect(boxAt([{...samples[0],offset:1},{...samples[1],offset:1.65,segment:1}],1.33)).toBeUndefined();
});

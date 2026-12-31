// Dense waypoints take zuegig several milliseconds. Keep them off the animation thread.
import createVegam from '../../wasm/vegam/vegam.js';
import {waypointReplay} from './motion.js';

self.onmessage = async ({data: {move, count}}) => {
  try {
    const result = waypointReplay(await createVegam(), move, count);
    self.postMessage({result});
  } catch (error) {
    self.postMessage({error: error.message});
  }
};

import createVegam from '../wasm/vegam/vegam.js';
import { createFilmPlanner } from './planner-core.js';

const ready = createVegam().then(createFilmPlanner);
self.onmessage = async ({ data: { id, cue, planner } }) => {
  try {
    // Copied, not transferred: the planner keeps the takes that do not depend on the cue.
    self.postMessage({ id, takes: (await ready).planModes(cue, planner) });
  } catch (error) {
    self.postMessage({ id, error: error.message });
  }
};

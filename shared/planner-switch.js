// TOPPRA3 / zuegig switch in the demo panel. zuegig plans with joint limits
// only, so the modes that limit the tool, the torque or the grip stay with
// TOPPRA3 and are disabled while zuegig is on.

/**
 * modes:    the data-mode values zuegig can plan (all of them if left out)
 * note:     shown under the switch while zuegig is on
 * base:     name of the other planner
 * before:   the panel section the switch goes above
 * onChange: called after a click; can also be set later on the returned object
 *
 * ?planner=zuegig in the address selects it on load. Call sync() once the mode
 * buttons work, so that a mode zuegig cannot plan is left before the first plan.
 */
export function createPlannerSwitch({ modes, note, base = 'TOPPRA3', before = '.compare', onChange }) {
  let planner = new URLSearchParams(location.search).get('planner') === 'zuegig' ? 'zuegig' : 'toppra3';

  const section = document.createElement('section');
  section.className = 'planner-switch';
  section.innerHTML = `<h2>Planner</h2>
    <div role="group" aria-label="Planner">
      <button type="button" data-planner="toppra3">${base}<small>times a fixed path</small></button>
      <button type="button" data-planner="zuegig">zuegig<small>moves between waypoints</small></button>
    </div>
    <p></p>`;
  document.querySelector(before).before(section);
  const buttons = [...section.querySelectorAll('button')];
  const modeButtons = [...document.querySelectorAll('#modes button[data-mode]')];
  const supported = (button) => !modes || modes.includes(button.dataset.mode);

  function show() {
    const zuegig = planner === 'zuegig';
    for (const b of buttons) b.setAttribute('aria-pressed', String(b.dataset.planner === planner));
    for (const b of modeButtons) {
      b.disabled = zuegig && !supported(b);
      b.title = b.disabled ? 'Needs limits that zuegig does not take. Planned with ' + base + '.' : '';
    }
    section.querySelector('p').textContent = zuegig ? note : '';
  }

  function sync() {
    const active = modeButtons.find((b) => b.getAttribute('aria-pressed') === 'true');
    if (active?.disabled) modeButtons.find((b) => !b.disabled).click();
  }

  for (const b of buttons) {
    b.addEventListener('click', () => {
      if (b.dataset.planner === planner) return;
      planner = b.dataset.planner;
      const url = new URL(location);
      if (planner === 'zuegig') url.searchParams.set('planner', planner);
      else url.searchParams.delete('planner');
      history.replaceState(null, '', url);
      show();
      sync();
      result.onChange?.();
    });
  }
  show();
  const result = { get planner() { return planner; }, sync, onChange };
  return result;
}

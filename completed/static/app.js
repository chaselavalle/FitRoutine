// Progressive enhancements: every core workflow also works without JavaScript.
const workout = document.querySelector('#workout_id');
const difficulty = document.querySelector('#difficulty');
if (workout && difficulty) {
  const updateDifficulties = (changed) => {
    const levels = (workout.selectedOptions[0]?.dataset.levels || '').split(',').filter(Boolean);
    for (const option of difficulty.options) {
      option.disabled = Boolean(option.value && levels.length && !levels.includes(option.value));
    }
    if (changed && difficulty.selectedOptions[0]?.disabled) difficulty.value = '';
    document.querySelector('#difficulty-help').textContent = levels.length
      ? `Supported: ${levels.map(level => level[0].toUpperCase() + level.slice(1)).join(', ')}.`
      : 'Choose a workout to see its supported difficulties.';
  };
  updateDifficulties(false);
  workout.addEventListener('change', () => updateDifficulties(true));
}
for (const form of document.querySelectorAll('[data-confirm]')) {
  form.addEventListener('submit', event => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
}
const form = document.querySelector('[data-dirty-form]');
if (form) {
  const snapshot = () => JSON.stringify([...new FormData(form)]);
  const initial = snapshot();
  let leaving = false;
  form.addEventListener('submit', () => { leaving = true; });
  window.addEventListener('beforeunload', event => {
    if (!leaving && snapshot() !== initial) { event.preventDefault(); event.returnValue = ''; }
  });
  document.querySelectorAll('[data-discard]').forEach(link => link.addEventListener('click', () => { leaving = true; }));
  const invalid = form.querySelector('[aria-invalid="true"]');
  if (invalid) invalid.focus();
}

'use strict';

const DAY_MS = 86_400_000;
const londonCalendar = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Europe/London', year: 'numeric', month: '2-digit', day: '2-digit',
});
const timelineTick = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC', year: '2-digit', month: 'short', day: 'numeric',
});
const timelineDate = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC', weekday: 'short', year: 'numeric', month: 'short', day: 'numeric',
});
const timelineRatings = ['0', '1', '2', '3', '4', '5', 'Unrated'];
let selectedTimelineDay;

function generationDay(row) {
  // Older imports can have a file timestamp as well as the original YAML date.
  const stamps = row.run_id ? [row.generation_timestamp, row.generation_datetime]
    : [row.generation_datetime, row.generation_timestamp];
  for (const stamp of stamps) {
    const text = String(stamp ?? '').trim();
    const compact = text.match(/^(\d{2})(\d{2})(\d{2})\d{4}$/);
    const calendar = compact ? `20${compact[1]}-${compact[2]}-${compact[3]}` : text.slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(calendar)) continue;
    const date = Date.parse(calendar + 'T00:00:00Z');
    if (!Number.isFinite(date) || new Date(date).toISOString().slice(0, 10) !== calendar) continue;
    if (compact || text === calendar) return date / DAY_MS;

    const zoned = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(text);
    const instant = Date.parse(text.replace(' ', 'T') + (zoned ? '' : 'Z'));
    if (!Number.isFinite(instant)) continue;
    // YAML and zone-free metadata already use their recorded calendar day.
    if (!zoned) return date / DAY_MS;
    const parts = Object.fromEntries(londonCalendar.formatToParts(instant).map(({type, value}) => [type, value]));
    return Date.UTC(+parts.year, +parts.month - 1, +parts.day) / DAY_MS;
  }
  return null;
}

function timelineRating(row) {
  const score = row.overall_score;
  return Number.isFinite(score) && score >= 0 && score <= 5 ? Math.round(score) : null;
}

function renderTimeline(root, source, matching) {
  let first = Infinity, last = -Infinity;
  for (const {generation_day: day} of source) {
    if (day === null) continue;
    first = Math.min(first, day);
    last = Math.max(last, day);
  }
  if (!Number.isFinite(first)) {
    root.innerHTML = '<p class="notice">This export has no generation dates. Choose the GBR shared platform snapshot in Research source when available.</p>';
    return;
  }

  const days = new Map();
  let dated = 0, peak = 0;
  for (const row of matching) {
    const day = row.generation_day;
    if (day === null) continue;
    if (!days.has(day)) days.set(day, {count: 0, ratings: Array(timelineRatings.length).fill(0)});
    const bucket = days.get(day);
    bucket.ratings[timelineRating(row) ?? 6]++;
    peak = Math.max(peak, ++bucket.count);
    dated++;
  }

  const span = last - first + 1;
  const position = day => (day - first + 0.5) * 100 / span;
  const bars = [...days].map(([day, bucket]) => (
    `<div class="timeline-bar" data-day="${day}" style="--x:${position(day)}%;--height:${bucket.count / peak * 100}%">` +
    bucket.ratings.map((count, rating) => count ? `<i data-rating="${rating}" style="flex-grow:${count}"></i>` : '').join('') + '</div>'
  )).join('');
  const tickCount = Math.min(5, span);
  const ticks = Array.from({length: tickCount}, (_, i) => (
    first + Math.round(i * (span - 1) / Math.max(1, tickCount - 1))
  ));
  const dateLabels = ticks.map((day, i) => {
    const edge = i === 0 ? ' first' : i === ticks.length - 1 ? ' last' : i % 2 ? ' extra' : '';
    return `<span class="timeline-tick${edge}" style="--x:${position(day)}%">${timelineTick.format(day * DAY_MS)}</span>`;
  }).join('');
  const ratings = timelineRatings.map((label, i) => (
    `<div data-rating="${i}"><dt>${label}</dt><dd>0</dd></div>`
  )).join('');
  const undated = matching.length - dated;
  root.innerHTML = `<article class="instrument timeline">
    <div class="cap"><h3>Generations per day</h3><small>${dated.toLocaleString()} ${dated === 1 ? 'take' : 'takes'} · ${span.toLocaleString()} ${span === 1 ? 'day' : 'days'}</small></div>
    <div class="timeline-plot" id="timelinePlot" style="--day-width:${100 / span}%" aria-hidden="true">${bars}<div class="timeline-marker"></div></div>
    <div class="timeline-ticks" aria-hidden="true">${dateLabels}</div>
    <label class="timeline-scrubber" for="timelineDay">Inspect day<input type="range" id="timelineDay" min="${first}" max="${last}" ${first === last ? 'disabled' : ''}></label>
    <div class="timeline-readout">
      <div class="timeline-total"><time id="timelineDate"></time><strong id="timelineCount"></strong></div>
      <div class="timeline-breakdown"><span>Overall rating · rounded</span><dl>${ratings}</dl></div>
    </div>
    <p class="subtext">London dates. Bar height shows the number of takes.${undated ? ` ${undated.toLocaleString()} ${undated === 1 ? 'take has' : 'takes have'} no generation date.` : ''}</p>
  </article>`;

  const plot = root.querySelector('#timelinePlot');
  const scrubber = root.querySelector('#timelineDay');
  const date = root.querySelector('#timelineDate');
  const count = root.querySelector('#timelineCount');
  const counts = root.querySelectorAll('.timeline-breakdown dd');
  let displayedDay;
  function showDay(day) {
    if (day === displayedDay) return;
    displayedDay = day;
    const bucket = days.get(day);
    const n = bucket?.count ?? 0;
    plot.style.setProperty('--active-day', position(day) + '%');
    date.dateTime = new Date(day * DAY_MS).toISOString().slice(0, 10);
    date.textContent = timelineDate.format(day * DAY_MS);
    count.textContent = `${n.toLocaleString()} ${n === 1 ? 'generation' : 'generations'}`;
    counts.forEach((item, i) => { item.textContent = (bucket?.ratings[i] ?? 0).toLocaleString(); });
  }
  function selectDay(day) {
    selectedTimelineDay = day;
    scrubber.value = day;
    showDay(day);
    scrubber.setAttribute('aria-valuetext', `${date.textContent}, ${count.textContent}`);
  }
  function pointedDay(event) {
    const box = plot.getBoundingClientRect();
    const offset = Math.floor((event.clientX - box.left) / box.width * span);
    return first + Math.max(0, Math.min(span - 1, offset));
  }
  plot.addEventListener('pointermove', event => { if (event.pointerType === 'mouse') showDay(pointedDay(event)); });
  plot.addEventListener('pointerleave', () => showDay(selectedTimelineDay));
  plot.addEventListener('click', event => selectDay(pointedDay(event)));
  scrubber.addEventListener('input', () => selectDay(scrubber.valueAsNumber));
  selectDay(selectedTimelineDay >= first && selectedTimelineDay <= last ? selectedTimelineDay : last);
}

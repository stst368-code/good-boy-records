export const REVIEW_SCORES=[
 ['audio_quality','Audio Quality'],['composition','Composition'],
 ['consistency','Consistency'],['realism','Realism']
];

export function mountReviewRatings(root,onChoose) {
 root.innerHTML=`<p id="ratingReminder" class="rating-reminder">A 5 rating is truly exceptional, reserve for tracks which literally could not be improved</p>
        <div class="rating" data-dimension="audio_quality"><div class="rating-label"><span>Audio Quality</span></div><p class="rating-guidance">Clarity, artifacts and glitching</p><div class="rating-values" role="group" aria-label="Audio Quality"></div><div class="rating-anchors"><div class="rating-anchor single" data-score-min="0" data-score-max="0"><span class="anchor-label">Pure noise</span></div><div class="rating-anchor range" data-score-min="1" data-score-max="2"><span class="rating-bracket" aria-hidden="true"></span><span class="anchor-label">Rough</span></div><div class="rating-anchor range" data-score-min="3" data-score-max="4"><span class="rating-bracket" aria-hidden="true"></span><span class="anchor-label">Clear</span></div><div class="rating-anchor single" data-score-min="5" data-score-max="5"><span class="anchor-label">Perfect</span></div></div></div>
        <div class="rating" data-dimension="composition"><div class="rating-label"><span>Composition</span></div><p class="rating-guidance">How closely does it match the intended cluster/genre? <span id="compositionGenre" class="intended-genre"></span></p><div class="rating-values" role="group" aria-label="Composition"></div><div class="rating-anchors"><div class="rating-anchor single" data-score-min="0" data-score-max="0"><span class="anchor-label">Unrelated</span></div><div class="rating-anchor range" data-score-min="1" data-score-max="2"><span class="rating-bracket" aria-hidden="true"></span><span class="anchor-label">Spin-off</span></div><div class="rating-anchor range" data-score-min="3" data-score-max="4"><span class="rating-bracket" aria-hidden="true"></span><span class="anchor-label">Clearly inspired</span></div><div class="rating-anchor single" data-score-min="5" data-score-max="5"><span class="anchor-label">Exact</span></div></div></div>
        <div class="rating" data-dimension="consistency"><div class="rating-label"><span>Consistency</span></div><p class="rating-guidance">Is it one unified song from start to finish?</p><div class="rating-values" role="group" aria-label="Consistency"></div><div class="rating-anchors"><div class="rating-anchor single" data-score-min="0" data-score-max="0"><span class="anchor-label">China shop bull</span></div><div class="rating-anchor range" data-score-min="1" data-score-max="2"><span class="rating-bracket" aria-hidden="true"></span><span class="anchor-label">Inconsistent</span></div><div class="rating-anchor range" data-score-min="3" data-score-max="4"><span class="rating-bracket" aria-hidden="true"></span><span class="anchor-label">Consistent</span></div><div class="rating-anchor single" data-score-min="5" data-score-max="5"><span class="anchor-label">Unified Song</span></div></div></div>
        <div class="rating" data-dimension="realism"><div class="rating-label"><span>Realism</span></div><p class="rating-guidance">Would the average person believe it was made by a human?</p><div class="rating-values" role="group" aria-label="Realism"></div><div class="rating-anchors"><div class="rating-anchor single" data-score-min="0" data-score-max="0"><span class="anchor-label">Slop</span></div><div class="rating-anchor range" data-score-min="1" data-score-max="2"><span class="rating-bracket" aria-hidden="true"></span><span class="anchor-label">Could fool mum</span></div><div class="rating-anchor range" data-score-min="3" data-score-max="4"><span class="rating-bracket" aria-hidden="true"></span><span class="anchor-label">Realistic</span></div><div class="rating-anchor single" data-score-min="5" data-score-max="5"><span class="anchor-label">Hyper-realistic</span></div></div></div>
      <p class="realism-note">Human production includes electronic, synthetic and chiptune music.</p>`;
 for(const row of root.querySelectorAll('.rating')){
  const key=row.dataset.dimension,label=row.querySelector('.rating-label span').textContent;
  const group=row.querySelector('.rating-values');
  for(let score=0;score<=5;score++){
   const button=document.createElement('button');
   button.type='button';button.textContent=score;button.dataset.score=score;
   button.setAttribute('aria-pressed','false');
   const anchor=[...row.querySelectorAll('.rating-anchor')].find(item=>
    score>=Number(item.dataset.scoreMin)&&score<=Number(item.dataset.scoreMax));
   const description=anchor?.querySelector('.anchor-label')?.textContent;
   button.setAttribute('aria-label',`${label}: ${score} out of 5${description?' — '+description:''}`);
   button.onclick=()=>onChoose(key,score);
   group.append(button);
  }
 }
 return {
  paint(values,disabled=false){
   for(const row of root.querySelectorAll('.rating')){
    for(const button of row.querySelectorAll('[data-score]')){
     button.disabled=disabled;
     button.setAttribute('aria-pressed',String(values[row.dataset.dimension]===Number(button.dataset.score)));
    }
   }
  }
 };
}

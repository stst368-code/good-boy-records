/* One desktop density for DOM controls and screen-space canvas geometry.
   Use CSS viewport pixels, not devicePixelRatio: OS/browser scaling already
   accounts for pixel density. Phones retain their dedicated layout. */
(() => {
  const root = document.documentElement;
  let scale = 1;
  const landscape = () => innerWidth > innerHeight && innerWidth <= 1180 && innerHeight <= 600;
  const mobile = () => innerWidth <= 900 || landscape();
  function sizes() {
    const lead=mobile()?62:72*scale,backing=mobile()?32:34*scale,gap=mobile()?8:12*scale;
    const cover=landscape()?Math.max(96,Math.min(252,innerHeight-184)):
      mobile()?Math.max(96,Math.min(252,innerHeight-76-164-lead-backing-gap-12)):450*scale;
    return {cover,lead,backing,gap};
  }
  function layout(width,height,anchor,{top=0,bottom=0}={}) {
    const m=sizes(),inset=16,between=landscape()?24:m.gap,lyricHeight=m.lead+m.backing;
    const clamp=(value,low,high)=>Math.max(low,Math.min(Math.max(low,high),value));
    let cover,lyrics;
    if(landscape()){
      const size=Math.min(m.cover,height-top-bottom-12),lyricWidth=Math.max(140,Math.min(640,width-size-between-inset*2));
      const total=size+between+lyricWidth,left=clamp(anchor.x-total/2,inset,width-total-inset);
      const cy=clamp(anchor.y,top+size/2,height-bottom-size/2-8);
      cover={x:left,y:cy-size/2,width:size,height:size};
      lyrics={x:left+size+between,y:cy-lyricHeight/2,width:lyricWidth,height:lyricHeight};
    }else{
      const size=Math.min(m.cover,width-inset*2),lyricWidth=mobile()?Math.min(width-inset*2,Math.max(size,width*.9)):size;
      const cx=mobile()?clamp(anchor.x,lyricWidth/2+inset,width-lyricWidth/2-inset):anchor.x;
      const cy=mobile()?clamp(anchor.y,top+size/2,height-bottom-size/2-between-lyricHeight-8):anchor.y;
      cover={x:cx-size/2,y:cy-size/2,width:size,height:size};
      lyrics={x:cx-lyricWidth/2,y:cy+size/2+between,width:lyricWidth,height:lyricHeight};
    }
    const left=Math.min(cover.x,lyrics.x),upper=Math.min(cover.y,lyrics.y);
    return {cover,lyrics,leadHeight:m.lead,backingHeight:m.backing,
      bounds:{x:left,y:upper,width:Math.max(cover.x+cover.width,lyrics.x+lyrics.width)-left,height:Math.max(cover.y+cover.height,lyrics.y+lyrics.height)-upper}};
  }
  function update() {
    scale = mobile() ? 1 : Math.max(1, Math.min(2.5, innerWidth / 1920, innerHeight / 1080));
    root.dataset.playerLayout=landscape()?'landscape':mobile()?'portrait':'desktop';
    root.style.setProperty('--display-scale', scale);
    root.style.setProperty('--display-height', `${innerHeight / scale}px`);
    root.style.setProperty('--display-width', `${innerWidth / scale}px`);
    const m=sizes();
    root.style.setProperty('--playing-cover-size',m.cover+'px');
    root.style.setProperty('--lead-row-height',m.lead+'px');
    root.style.setProperty('--backing-row-height',m.backing+'px');
  }
  window.GBRDisplay = Object.freeze({
    get scale() { return scale; },
    get mobile() { return mobile(); },
    get landscape() { return landscape(); },
    get coverSize() { return sizes().cover; },
    get lyricHeight() { const m=sizes();return m.lead+m.backing; },
    layout,
  });
  update();
  addEventListener('resize', update);
})();

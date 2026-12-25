/* One desktop density for DOM controls and screen-space canvas geometry.
   Use CSS viewport pixels, not devicePixelRatio: OS/browser scaling already
   accounts for pixel density. Phones retain their dedicated layout. */
(() => {
  const root = document.documentElement;
  let scale = 1;
  const landscape = () => innerWidth > innerHeight && innerWidth <= 1180 && innerHeight <= 600;
  const mobile = () => innerWidth <= 900 || landscape();
  function sizes() {
    return GBRLyrics.geometry(innerWidth,innerHeight);
  }
  function layout(width,height,anchor,{top=0,bottom=0,worldAnchored=false,coverZoom=1}={}) {
    // Fit the player at the home position, then translate with the projected galaxy centre.
    const projected=anchor;
    if(worldAnchored)anchor={x:width/2,y:height/2};
    const m=sizes(),inset=16,lyricHeight=m.lead+m.backing;
    const scaledCover=m.cover*Math.max(.2,Math.min(2,Number(coverZoom)||1));
    const clamp=(value,low,high)=>Math.max(low,Math.min(Math.max(low,high),value));
    let cover,lyrics,leadHeight=m.lead;
    if(landscape()){
      const between=18,available=Math.max(1,height-top-bottom-8);
      const size=Math.min(scaledCover,available,Math.max(1,width-inset*2-between-140));
      const lyricWidth=Math.min(700,width-size-between-inset*2),rows=Math.min(lyricHeight,available);
      const rowHeight=Math.max(size,rows);
      leadHeight=Math.round(rows*m.lead/lyricHeight);
      const total=size+between+lyricWidth,left=clamp(anchor.x-total/2,inset,width-total-inset);
      const cy=clamp(anchor.y,top+rowHeight/2,height-bottom-rowHeight/2-8);
      cover={x:left,y:cy-size/2,width:size,height:size};
      lyrics={x:left+size+between,y:cy-rows/2,width:lyricWidth,height:rows};
    }else{
      const between=m.gap;
      const size=Math.min(scaledCover,width-inset*2,mobile()?Math.max(1,height-top-bottom-between-lyricHeight-8):Math.max(m.cover,(height/2-between-lyricHeight-8)*2)),lyricWidth=mobile()?Math.min(width-inset*2,Math.max(size,width*.9)):size;
      const cx=mobile()?clamp(anchor.x,lyricWidth/2+inset,width-lyricWidth/2-inset):anchor.x;
      const cy=mobile()?clamp(anchor.y,top+size/2,height-bottom-size/2-between-lyricHeight-8):anchor.y;
      cover={x:cx-size/2,y:cy-size/2,width:size,height:size};
      lyrics={x:cx-lyricWidth/2,y:cy+size/2+between,width:lyricWidth,height:lyricHeight};
    }
    if(worldAnchored){
      const dx=projected.x-anchor.x,dy=projected.y-anchor.y;
      for(const rect of [cover,lyrics]){rect.x+=dx;rect.y+=dy;}
    }
    const left=Math.min(cover.x,lyrics.x),upper=Math.min(cover.y,lyrics.y);
    return {cover,lyrics,leadHeight,backingHeight:lyrics.height-leadHeight,
      bounds:{x:left,y:upper,width:Math.max(cover.x+cover.width,lyrics.x+lyrics.width)-left,height:Math.max(cover.y+cover.height,lyrics.y+lyrics.height)-upper}};
  }
  function update() {
    scale = mobile() ? 1 : Math.max(1, Math.min(2.5, innerWidth / 1920, innerHeight / 1080));
    root.dataset.playerLayout=landscape()?'landscape':mobile()?'portrait':'desktop';
    root.style.setProperty('--display-scale', scale);
    root.style.setProperty('--display-height', `${innerHeight / scale}px`);
    root.style.setProperty('--display-width', `${innerWidth / scale}px`);
    // The guide and analytics share density scaling without a lyric player.
    if(window.GBRLyrics){
      const m=sizes();
      root.style.setProperty('--playing-cover-size',m.cover+'px');
      root.style.setProperty('--lead-row-height',m.lead+'px');
      root.style.setProperty('--backing-row-height',m.backing+'px');
      root.style.setProperty('--mobile-panel-height',m.dockHeight+'px');
    }
  }
  window.GBRDisplay = Object.freeze({
    get scale() { return scale; },
    get mobile() { return mobile(); },
    get landscape() { return landscape(); },
    get coverSize() { return sizes().cover; },
    get dockHeight() { return sizes().dockHeight; },
    get lyricHeight() { const m=sizes();return m.lead+m.backing; },
    layout,
  });
  update();
  addEventListener('resize', update);
})();

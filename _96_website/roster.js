(() => {
  let roster={labels:[],tracks:{}},request;
  const format='gbr-roster-v1';
  async function read(url) {
    try {
      const response=await fetch(url,{signal:AbortSignal.timeout(3500)});
      if (!response.ok) return null;
      const data=await response.json();
      return data?.format===format&&Array.isArray(data.labels)&&data.tracks ? data : null;
    } catch { return null; }
  }

  function load(change) {
    return request||=(async()=>{
      const live=read(new URL('roster.json',window.GBR_RELEASE_CATALOGUE));
      const base=await read('roster.json');
      if(base){roster=base;change();}
      const update=await live;
      if(update){roster={labels:update.labels,tracks:{...roster.tracks,...update.tracks}};change();}
    })();
  }

  function credit(track) {
    const row=roster.tracks[track.id]||track.credits;
    if (!row) return null;
    const label=roster.labels.find(profile=>profile.id===row.label);
    return {id:row.label,name:label?.name||row.label_name||row.label,
      artistNames:(row.artists||[]).map((id,i)=>label?.artists.find(member=>member.id===id)?.name||row.artist_names?.[i]||id),
      artists:row.artists||[]};
  }

  function render(root,{labelId,artistId,navigate,tracks,title,variant,play}) {
    root.replaceChildren();
    root.classList.add('roster-directory');
    const active=roster.labels.filter(row=>!row.archived);
    const label=active.find(row=>row.id===labelId),artist=label?.artists.find(row=>row.id===artistId&&!row.archived);
    const profile=artist||label;
    const button=(text,action)=>{
      const element=document.createElement('button');element.type='button';element.className='queue-button';
      element.textContent=text;element.onclick=action;return element;
    };
    const choices=(profiles,choose)=>{
      const list=document.createElement('div');list.className='roster-choices';
      for(const row of profiles){
        const entry=button(row.name,()=>choose(row.id));
        if(row.image){const artwork=image(row.image);if(artwork)entry.prepend(artwork);}
        list.append(entry);
      }
      return list;
    };
    function image(src) {
      try {
        const url=new URL(src,location.href);
        if(url.protocol!=='https:'&&url.origin!==location.origin)return null;
        const img=document.createElement('img');img.alt='';img.src=url.href;img.loading='lazy';return img;
      } catch { return null; }
    }
    if(!profile){root.append(choices(active,id=>navigate(id)));return;}
    const header=document.createElement('nav');header.setAttribute('aria-label','Profile navigation');
    header.append(button('All labels',()=>navigate()));
    if(artist)header.append(button(label.name,()=>navigate(label.id)));
    root.append(header);
    const bio=document.createElement('section');bio.className='roster-profile';
    if(profile.image){const artwork=image(profile.image);if(artwork)bio.append(artwork);}
    const name=document.createElement('h2');name.textContent=profile.name;bio.append(name);
    if(profile.caption){const caption=document.createElement('p');caption.textContent=profile.caption;bio.append(caption);}
    root.append(bio);
    const members=label.artists.filter(row=>!row.archived);
    if(!artist&&members.length)root.append(choices(members,id=>navigate(label.id,id)));
    const releases=tracks.filter(track=>{
      const assignment=credit(track);
      return assignment?.id===label.id&&(!artist||assignment.artists.includes(artist.id));
    });
    if(releases.length){
      const heading=document.createElement('h3');heading.textContent='Releases';root.append(heading);
      const list=document.createElement('div');list.className='roster-releases';
      for(const track of releases.sort((a,b)=>title(a).localeCompare(title(b))||variant(a).localeCompare(variant(b)))){
        list.append(button([title(track),variant(track)].filter(Boolean).join(' · '),()=>play(track.id)));
      }
      root.append(list);
    }
  }

  window.GBRRoster={load,credit,render};
})();

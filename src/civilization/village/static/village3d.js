// World coordinates use one unit per simulation tile.
function createVillageView(canvas, inspect) {
  const T = window.THREE;
  const renderer = new T.WebGLRenderer({canvas, antialias:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFSoftShadowMap;
  const scene = new T.Scene(), camera = new T.OrthographicCamera(-12,12,9,-9,.1,160);
  scene.background = new T.Color(0xbdd9d3);
  scene.add(new T.HemisphereLight(0xfff4ce,0x949878,2));
  const sun = new T.DirectionalLight(0xffdfaa,2.1);
  sun.position.set(-12,22,13); sun.castShadow=true;
  Object.assign(sun.shadow.camera,{left:-32,right:32,top:32,bottom:-32});
  sun.shadow.camera.updateProjectionMatrix();
  sun.shadow.mapSize.set(2048,2048); sun.shadow.normalBias=.025; scene.add(sun);
  const materials=new Map(), shapes={
    box:new T.BoxGeometry(), ball:new T.IcosahedronGeometry(.55,0),
    cone:new T.ConeGeometry(.65,1,7), cylinder:new T.CylinderGeometry(.5,.58,1,8),
    roof:new T.CylinderGeometry(.72,.72,1,3)
  };
  function mesh(parent,shape,color,x,y,z,w,h,d) {
    if(!materials.has(color)) materials.set(color,new T.MeshStandardMaterial({color,flatShading:true}));
    const m=new T.Mesh(shapes[shape],materials.get(color));
    m.position.set(x,y,z); m.scale.set(w,h,d); m.castShadow=m.receiveShadow=true;
    parent.add(m); return m;
  }
  let terrain, signature, yaw=.45, zoom=1,follow=false,lastFrame,selected;
  const people=new Map(), ray=new T.Raycaster();
  const effects=createVillageEffects(T,scene);
  let types=new Set(),effectKey, lastCropTick, cropTickStart;
  const growing=[];
  const baseJob = occupation => occupation.replace(/^hill_/, '');
  function build(s) {
    const winter=types.has('winter'), dry=types.has('drought');
    const storm=types.has('storm')||types.has('hurricane');
    growing.length=0;
    scene.background.set(winter?0xd6e8f3:dry?0xffdda1:0xbdd9d3);
    if(storm)scene.background.lerp(new T.Color(0x8c9fae),.68);
    sun.color.set(storm?0xc4d6df:winter?0xe3eeff:dry?0xffc56d:0xffdfaa);
    if(terrain)scene.remove(terrain);
    terrain=new T.Group();scene.add(terrain);
    const part=(...args)=>mesh(terrain,...args), box=(...args)=>part('box',...args);
    box(0x997147,s.width/2-.5,-.63,s.height/2-.5,s.width,1.12,s.height);
    box(winter?0xe5eef2:dry?0xc9a363:0xa7be73,s.width/2-.5,-.11,s.height/2-.5,s.width,.22,s.height);
    const markets=s.buildings.filter(b=>b.kind==='market'&&!b.planned);
    const contact=s.first_contact;
    if(contact){
      const [,z]=contact.passage;
      const west=contact.settlements.Riverside.end_x-1;
      const east=contact.settlements.Hill.origin_x;
      box(0xdabc87,(west+east)/2,.018,z,east-west+.55,.028,.72);
      if(!contact.opened){
        const [x]=contact.passage;
        for(const side of [-1,1])box(0x78543d,x,.46,z+side*.44,.2,.92,.17).name='Mountain pass gate';
        for(const y of [.34,.7])box(0xa87346,x,y,z,.14,.14,.99).name='Mountain pass gate';
      }
      for(const [name,stock] of Object.entries(contact.settlements)){
        const sign=new T.Sprite(labelMaterial(name));
        sign.name=name;
        sign.position.set((stock.origin_x+stock.end_x-1)/2,.28,s.height-.14);
        sign.scale.set(4.8,1.2,1);
        terrain.add(sign);
      }
    }
    for(const b of s.buildings){
      const x=b.x+(b.w-1)/2,z=b.y+(b.h-1)/2;
      if(b.planned){
        if(s.frontier?.construction[b.id]){
          for(const dx of [-1,1])for(const dz of [-1,1]){
            box(0xa87346,x+dx*(b.w/2-.22),.24,z+dz*(b.h/2-.22),.13,.48,.13);
          }
        }
        continue;
      }
      const region=settlementAt(s,b.door[0])?.[0];
      const market=contact
        ? markets.find(site=>region && settlementAt(s,site.door[0])?.[0]===region)
        : markets[0];
      if(market){
        const [a,c]=b.door,[u,v]=market.door;
        box(0xdabc87,(a+u)/2,.012,c,Math.abs(a-u)+.55,.025,.55);
        box(0xdabc87,u,.014,(c+v)/2,.55,.025,Math.abs(c-v)+.55);
      }
      if(b.kind==='trail')continue;
      if(b.kind==='forest'){
        for(let i=0;i<b.w*b.h;i++){
          const a=b.x+i%b.w,z1=b.y+Math.floor(i/b.w);
          if(a===b.door[0]&&z1===b.door[1])continue;
          box(0x755438,a,.5,z1,.22,1,.22);
          if(types.has('hurricane') || (types.has('wood_shortage') && i%2===0)) {
            terrain.children[terrain.children.length-1].scale.y=.28;
            terrain.children[terrain.children.length-1].position.y=.14;
            continue;
          }
          part('cone',i%2?0x397455:0x498354,a,1.25,z1,1.35,1.95,1.35);
          part('cone',winter?0xf1f6ff:0x629552,a,1.96,z1,.9,1.35,.9);
        }
      }else if(b.kind==='farm'){
        box(0x987144,x,.06,z,b.w-.12,.12,b.h-.12);
        const crop=s.frontier?.crops[b.id];
        for(let i=0;i<b.w*3;i++)for(let j=0;j<b.h;j++){
          const row=b.x-.29+i/3;
          if(s.crop_weather_blocked||(s.frontier&&!crop)){
            box(0x805931,row,.125,b.y+j,.11,.025,.78);
            continue;
          }
          const height=types.has('harvest')?.94:.63;
          const stalk=part('cone',i%3?0xeac054:0xf4d777,row,.35,b.y+j,.29,height,.69);
          if(crop){
            stalk.name=b.id+' growing crop';
            growing.push({stalk,crop,height,phase:i+j*.4});
          }
        }
      }else if(b.kind==='market'){
        for(const side of [-1,1]){
          const a=x+side*b.w*.29;
          box(0xa87346,a,.46,z,.95,.78,1.55);
          for(const dz of [-.67,.67])box(0x774c35,a,1,z+dz,.1,1.8,.1);
          for(let i=0;i<6;i++)box(i%2?0xffe8b7:0xcc6246,a,1.78,z-.7+i*.28,1.4,.17,.29);
          for(let i=0;i<5;i++)part('ball',i%2?0xe78142:0xbcca58,a+.32,.96,z-.55+i*.25,.28,.28,.28);
        }
      }else if(b.kind==='quarry'){
        part('ball',0x797f80,x,.5,z,b.w,1.5,b.h);
      }else{
        const w=b.w*.74,d=b.h*.71,forge=b.kind==='workshop';
        box(forge?0xa9a094:0xf4d8a2,x,.7,z,w,1.4,d);
        for(const k of [-1,1])box(0x78543d,x+k*(w/2-.06),.69,z+d/2,.11,1.4,.13);
        const roof=part('roof',winter?0xf6f9ff:forge?0x545e6c:0xb85b41,x,1.64,z,w*1.02,d+.45,1.14);
        roof.rotation.x=Math.PI/2;
        box(0x754b32,x,.39,z+d/2+.02,.45,.78,.09);
        box(0xffc46a,x+w*.31,.88,z+d/2+.02,.28,.34,.09);
        box(0x716957,x+w*.27,1.82,z-.2,.32,1.4,.36);
        if(forge&&!s.damaged_workshops?.includes(b.id))box(0xff9442,x+w*.35,.4,z+d/2+.13,.46,.45,.24);
      }
    }
    for(const o of s.obstacles){
      const x=o.x+(o.w-1)/2,z=o.y+(o.h-1)/2;
      if(o.kind==='water')box(winter?0xb9deec:0x69b4bf,x,.055,z,o.w,.1,o.h);
      else if(contact && x===contact.passage[0]){
        for(let tile=o.y;tile<o.y+o.h;tile++){
          const height=1.8+.65*Math.sin(tile*2.1);
          const rock=part('ball',winter?0xc7d3d7:0x929893,x,height*.38,tile,1.55,height,1.7);
          rock.rotation.y=tile*.81;
        }
      }else part('ball',0x929893,x,.25,z,o.w,.83,o.h);
    }
  }
  // Display recent ledger outcomes beside the citizen who caused them.
  const labels = new Map(), notices = new Map();
  const eventNames = {
    message_sent:'Message',trade_proposed:'Offer',trade_accepted:'Trade ✓',
    trade_rejected:'Declined',trade_countered:'Counteroffer',gift_given:'Gift',
    contract_pending:'Promise',contract_kept:'Kept ✓',contract_broken:'Default',
    pantry_meal:'Pantry meal',went_hungry:'Hungry',contributed:'Donated',
    voted:'Voted',trained:'New job',quarried:'Stone',workshop_repaired:'Repaired',
    arrived_in_village:'Arrived',training_started:'Training',training_failed:'Training stopped',
    contract_active:'Accepted',contract_declined:'Promise declined',
    clan_announcement:'Speaking',clan_rumor:'Sharing news',clan_investigation:'Inquiry',
    clan_contest:'Confrontation',clan_duty:'On duty',
    building_started:'Building',building_completed:'Built',crop_planted:'Planted',
    wood_gathered:'Gathered wood',weather_injury:'Injured',
    first_contact:'First contact',contact_met:'Met visitor',contact_warning:'Warning',
    contact_greeted:'Greeting',contact_threatened:'Threat',landmark_discovered:'Discovered',
    daily_meal:'Ate',tool_broke:'Tool broke',shelter_built:'Shelter built'
  };
  const majorEvents = new Set(['trade_accepted','gift_given','contract_kept','contract_broken',
    'workshop_repaired','arrived_in_village','went_hungry','trained','tool_broke','shelter_built']);
  function signal(events,tick){
    if(lastFrame && tick<lastFrame.tick)notices.clear();
    for(const e of events){
      if(!e.actor || e.tick>tick || tick-e.tick>3)continue;
      const output=Object.entries(e.data||{}).find(([item,n])=>
        ['food','wood','tools','stone'].includes(item)&&n>0);
      const label=e.type==='work_completed'&&output
        ? '+'+output[1]+' '+output[0] : eventNames[e.type];
      if(!label)continue;
      const priority=majorEvents.has(e.type)?2:e.type==='daily_meal'?0:1;
      const previous=notices.get(e.actor);
      if(previous && previous.until>=tick && previous.priority>priority)continue;
      notices.set(e.actor,{label,until:e.tick+4,priority});
    }
  }
  function labelMaterial(label){
    if(!labels.has(label)){
      const plate=document.createElement('canvas');plate.width=256;plate.height=64;
      const ctx=plate.getContext('2d');ctx.fillStyle='#244638';ctx.fillRect(0,0,256,64);
      ctx.fillStyle='#fff3ce';ctx.font='bold 36px system-ui';ctx.textAlign='center';
      ctx.fillText(label,128,45,244);
      const map=new T.CanvasTexture(plate);map.colorSpace=T.SRGBColorSpace;
      labels.set(label,new T.SpriteMaterial({map,transparent:true,depthWrite:false}));
    }
    return labels.get(label);
  }
  function citizen(c){
    const root=new T.Group();scene.add(root);
    const piece=(...args)=>mesh(root,...args);
    const legs=[-.095,.095].map(x=>piece('box',0x494c48,x,.15,0,.135,.29,.16));
    piece('cylinder',c.color,0,.47,0,.43,.44,.34);
    piece('ball',0xd8a275,0,.81,0,.36,.4,.37);
    piece('cylinder',c.wealthy_merchant?0xffd255:baseJob(c.occupation)==='farmer'?0xdfb957:0x674c3e,
      0,.95,0,.4,.12,.38);
    const coins=c.wealthy_merchant?new T.Group():null;
    if(coins){
      root.name='wealthy merchant';
      coins.position.y=1.13;root.add(coins);
      for(let i=0;i<4;i++){
        const angle=i*Math.PI/2;
        mesh(coins,'ball',0xffdc4e,Math.cos(angle)*.39,.03*i,Math.sin(angle)*.39,.15,.15,.15);
      }
    }
    const arms=[-.235,.235].map(x=>piece('box',c.color,x,.52,0,.12,.29,.14));
    const ring=new T.Mesh(new T.RingGeometry(.31,.39,24),new T.MeshBasicMaterial({color:0xffcf49,side:T.DoubleSide}));
    ring.rotation.x=-Math.PI/2;ring.position.y=.035;root.add(ring);
    if(c.id.startsWith('arrival-')){
      // A traveller carries their starting supplies in a pack.
      const bag=(x,y,size,color)=>piece('box',color,x,y,-.2,size,size,.2);
      bag(0,.52,.28,0x885e42);
      if(c.name.startsWith('Morgan')){
        bag(-.19,.45,.19,0xb78548);bag(.19,.45,.19,0xb78548);
      }
    }
    const prop=new T.Group();arms[1].add(prop);
    root.userData.id=c.id;return {root,legs,arms,ring,prop,coins};
  }
  function draw(s,pos,id,now){
    selected=id; lastFrame=s;
    for(const [citizen,notice] of notices)if(notice.until<s.tick)notices.delete(citizen);
    types=new Set((s.active_events||[]).map(e=>e.type));
    const contact=s.first_contact;
    const layout=contact && [contact.opened,contact.passage,Object.entries(contact.settlements)
      .map(([name,stock])=>[name,stock.origin_x,stock.end_x])];
    const stocks=contact && Object.values(contact.settlements).map(stock=>
      [Math.min(12,Math.ceil(stock.pantry/3)),Math.min(9,Math.ceil(stock.wood/4))]);
    const fields=s.frontier && [s.frontier.crops,Object.keys(s.frontier.construction)];
    const key=JSON.stringify([s.width,s.height,s.buildings,s.obstacles,[...types],layout,
      fields,s.crop_weather_blocked,s.damaged_workshops]);
    const currentEffects=JSON.stringify([key,s.community.storm,s.community.ballot,s.community.sharing_custom,s.community.sheltered,s.community.technologies,Math.min(12,Math.ceil(s.community.pantry/3)),Math.min(9,Math.ceil(s.woodlot_stock/4)),stocks,s.hazards?.fires]);
    if(currentEffects!==effectKey){effects.rebuild(s,types);effectKey=currentEffects;}
    effects.animate(now,s);
    if(signature!==key){signature=key;build(s);}
    if(lastCropTick!==s.tick){lastCropTick=s.tick;cropTickStart=now;}
    const cropTime=s.tick+(s.playing?Math.min(1,(now-cropTickStart)*s.speed/1000):0);
    for(const {stalk,crop,height,phase} of growing){
      const progress=Math.max(0,Math.min(1,(cropTime-crop.planted)/(crop.ready-crop.planted)));
      stalk.scale.y=height*(.12+.88*progress);
      stalk.position.y=.12+stalk.scale.y*.5;
      stalk.rotation.z=Math.sin(now*.0025+phase)*.09*progress;
    }
    const groups=new Map();
    for(const c of s.citizens){
      const tile=c.x+','+c.y;
      if(!groups.has(tile))groups.set(tile,[]);
      groups.get(tile).push(c.id);
    }
    for(const [key,p] of people)if(!s.citizens.some(c=>c.id===key)){scene.remove(p.root);p.ring.geometry.dispose();p.ring.material.dispose();people.delete(key);}
    for(const c of s.citizens){
      if(!people.has(c.id))people.set(c.id,citizen(c));
      const p=people.get(c.id),pt=pos[c.id]||c,g=groups.get(c.x+','+c.y);
      const angle=g.indexOf(c.id)*Math.PI*2/g.length,r=g.length>1?.12*g.length:0;
      const x=pt.x+r*Math.cos(angle),z=pt.y+r*Math.sin(angle);
      if(c.activity==='moving'){
        const dx=x-p.root.position.x,dz=z-p.root.position.z;
        if(Math.abs(dx)+Math.abs(dz)>.002)p.root.rotation.y=Math.atan2(dx,dz);
      }
      p.root.position.set(x,.07,z);
      const swing=Math.sin(now*.009+c.name.length);
      if(p.coins){p.coins.rotation.y=now*.002;p.coins.position.y=1.16+swing*.07;}
      p.legs.forEach((leg,i)=>leg.rotation.x=c.activity==='moving'?swing*(i?-.52:.52):0);
      p.arms.forEach((arm,i)=>arm.rotation.x=c.activity==='working'?-.7+swing*.65:c.activity==='moving'?swing*(i?.35:-.35):0);
      const job=baseJob(c.occupation);
      if(p.job!==job){
        p.prop.clear();p.job=job;
        const tool=(shape,color,x,y,z,w,h,d)=>mesh(p.prop,shape,color,x,y,z,w,h,d);
        if(['lumberjack','toolmaker','builder','farmer'].includes(p.job)){
          tool('box',0x805339,0,.05,.16,.055,.08,.54);
          tool('box',p.job==='farmer'?0xc89949:0x8d9caa,0,.08,.39,
            p.job==='lumberjack'?.27:.19,.15,.10);
        } else tool('ball',p.job==='merchant'?0xa26741:0xc2a15b,0,-.12,.12,.31,.25,.22);
      }
      p.root.rotation.z=c.activity==='resting'?.72:c.weather_injured?.12:0;
      p.prop.rotation.x=c.activity==='training'?Math.sin(now*.006)*.6:0;
      const notice=notices.get(c.id);
      if(notice && s.tick<=notice.until){
        if(!p.badge){
          p.badge=new T.Sprite(labelMaterial(notice.label));
          p.badge.position.y=1.53;p.badge.scale.set(1.36,.34,1);p.root.add(p.badge);
        }
        p.badge.material=labelMaterial(notice.label);p.badge.visible=true;
      } else if(p.badge)p.badge.visible=false;
      p.ring.visible=c.id===id;
    }
    const w=canvas.clientWidth,h=canvas.clientHeight;if(!w||!h)return;
    if(renderer.domElement.width!==Math.floor(w*renderer.getPixelRatio())||renderer.domElement.height!==Math.floor(h*renderer.getPixelRatio()))renderer.setSize(w,h,false);
    const target=follow&&people.get(id)?.root.position || new T.Vector3((s.width-1)/2,0,(s.height-1)/2);
    const span=Math.max((s.width*Math.abs(Math.cos(yaw))+s.height*Math.abs(Math.sin(yaw)))*h/w,(s.height*Math.abs(Math.cos(yaw))+s.width*Math.abs(Math.sin(yaw)))*.65+2)*.56/zoom;
    Object.assign(camera,{top:span,bottom:-span,left:-span*w/h,right:span*w/h});
    camera.position.set(target.x+32*Math.sin(yaw),target.y+26,target.z+32*Math.cos(yaw));
    camera.lookAt(target);camera.updateProjectionMatrix();
    sun.intensity=1.65+.55*Math.cos((s.tick%s.ticks_per_day)/s.ticks_per_day*2*Math.PI-Math.PI);
    renderer.render(scene,camera);
  }
  function command(cmd){
    if(cmd==='left')yaw-=Math.PI/8;if(cmd==='right')yaw+=Math.PI/8;
    if(cmd==='in')zoom=Math.min(3,zoom*1.24);if(cmd==='out')zoom=Math.max(.65,zoom/1.24);
    if(cmd==='follow')follow=!follow;
    if(cmd==='reset'){yaw=.45;zoom=1;follow=false;}
  }
  canvas.onclick=e=>{
    if(!lastFrame)return;
    const rect=canvas.getBoundingClientRect();
    ray.setFromCamera({x:(e.clientX-rect.left)/rect.width*2-1,y:1-2*(e.clientY-rect.top)/rect.height},camera);
    const hit=ray.intersectObjects([...people.values()].map(p=>p.root),true)[0];
    if(hit){
      let owner=hit.object;
      while(owner&&!owner.userData.id)owner=owner.parent;
      if(owner)inspect(owner.userData.id);
    }
  };
  return {draw,command,signal};
}

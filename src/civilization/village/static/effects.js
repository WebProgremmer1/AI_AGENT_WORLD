function settlementAt(snapshot, x) {
  return Object.entries(snapshot.first_contact?.settlements || {}).find(
    ([, stock]) => x >= stock.origin_x && x < stock.end_x
  );
}

// Each batch shares a single draw call. Positions come from the map in the snapshot.
function createVillageEffects(T, scene) {
  const layer = new T.Group();
  scene.add(layer);
  const dummy = new T.Object3D();
  const shapes = {flake:new T.IcosahedronGeometry(1,0), block:new T.BoxGeometry(),
    stalk:new T.CylinderGeometry(.4,.4,1,7), crown:new T.ConeGeometry(.65,1,7)};
  const mats = new Map();
  const batches = new Map();
  const precipitation = new Map();
  let width, depth, windy, fireSites=[], lastStrike="", flashUntil=0;
  const bolt = new T.Line(new T.BufferGeometry(),
    new T.LineBasicMaterial({color:0xfff5c2,transparent:true}));
  bolt.visible=false;bolt.name='lightning bolt';layer.add(bolt);
  const flash=new T.PointLight(0xe9f2ff,0,19);layer.add(flash);
  function batch(name, shape, color, positions) {
    if (!positions.length) return;
    if (!mats.has(color)) mats.set(color,new T.MeshStandardMaterial({color,flatShading:true}));
    const m = new T.InstancedMesh(shapes[shape],mats.get(color),positions.length);
    m.name=name;
    positions.forEach(([x,y,z,w,h,d,angle=0,tilt=0],i)=>{
      dummy.position.set(x,y,z); dummy.scale.set(w,h,d); dummy.rotation.set(tilt,angle,0);
      dummy.updateMatrix(); m.setMatrixAt(i,dummy.matrix);
    });
    m.instanceMatrix.needsUpdate=true; m.receiveShadow=true;
    layer.add(m); batches.set(name,m); return m;
  }
  function rebuild(s,types) {
    for(const [name,m] of batches){
      if(precipitation.has(name))continue;
      layer.remove(m);m.dispose();batches.delete(name);
    }
    const resized=width!==s.width || depth!==s.height;
    width=s.width;depth=s.height;
    const weather=new Set(types);
    windy=types.has('hurricane');
    if(windy)weather.add('storm');
    for(const [event,name,shape,color] of [
      ['winter','snow','flake',0xffffff],['storm','rain','block',0x9fcbdc]
    ]){
      if(precipitation.has(name) && (resized || !weather.has(event))){
        const old=precipitation.get(name);
        layer.remove(old);old.dispose();precipitation.delete(name);batches.delete(name);
      }
      if(weather.has(event) && !precipitation.has(name)){
        const count=Math.ceil(width*depth*.85);
        const particles=batch(name,shape,color,Array.from({length:count},()=>[0,0,0,1,1,1]));
        particles.frustumCulled=false;
        precipitation.set(name,particles);
      }
    }
    if(windy){
      const count=Math.ceil(width*depth*.12);
      const debris=batch('hurricane debris','flake',0xb58b58,
        Array.from({length:count},()=>[0,0,0,1,1,1]));
      debris.frustumCulled=false;
      const gusts=batch('hurricane wind bands','block',0xc6d9d6,
        Array.from({length:Math.max(14,width)},()=>[0,0,0,1,1,1]));
      gusts.frustumCulled=false;
    }
    fireSites=s.hazards?.fires || [];
    if(fireSites.length){
      const dots=Array.from({length:fireSites.length*7},()=>[0,0,0,1,1,1]);
      batch('lightning fires','flake',0xff6a24,dots).frustumCulled=false;
      batch('fire smoke','flake',0x534c49,dots).frustumCulled=false;
    }
    const random=i=>{const v=Math.sin(i*78.233+4.19)*43758.5453;return v-Math.floor(v);};
    if(types.has('drought')){
      const radius=s.active_events.find(e=>e.type==='drought')?.parameters.food_yield_multiplier<.5?1.1:.78;
      batch('sun','flake',0xffd448,[[width*.72,5.4,-1,radius,radius,radius]]);
      batch('rays','flake',0xffbd40,Array.from({length:10},(_,i)=>{
        const a=i*Math.PI/5;return [width*.72+Math.cos(a)*(radius+.36),5.4+Math.sin(a)*(radius+.36),-1,.1,.1,.1];
      }));
      batch('dry earth','block',0xa98152,Array.from({length:width*2},(_,i)=>
        [random(i)*width-.5,.023,random(i+80)*depth-.5,.28,.02,.035,random(i+40)*3]));
    }
    if(weather.has('storm'))batch('clouds','flake',0x596e80,Array.from({length:14},(_,i)=>
      [width*(.16+.64*random(i)),4+random(i+20),depth*.1+random(i+90),1.9,.68,1.2]));
    for(const b of s.buildings){
      if(b.planned)continue;
      const x=b.x+(b.w-1)/2,z=b.y+(b.h-1)/2;
      const stock=settlementAt(s,b.door[0])?.[1];
      if(b.kind==='forest'){
        const logs=Math.min(9,Math.ceil((stock?.wood ?? s.woodlot_stock ?? 0)/4));
        batch(b.id+' log pile','stalk',0x9d6942,Array.from({length:logs},(_,i)=>
          [b.door[0]-.34+(i%3)*.17,.12+Math.floor(i/3)*.15,b.door[1]-.35,
            .17,.58,.17,0,Math.PI/2]));
      }
      if(b.kind==='farm'&&types.has('harvest')&&!s.crop_weather_blocked
          &&(!s.frontier||s.frontier.crops[b.id]?.ready<=s.tick))
        batch(b.id+' harvest','flake',0xf29737,Array.from({length:b.w*b.h},(_,i)=>
          [b.x+i%b.w,.48,b.y+Math.floor(i/b.w),.3,.31,.3]));
      if(b.kind==='workshop'&&s.damaged_workshops?.includes(b.id))
        batch(b.id+' repairs','block',0xc67b44,[[-.32,0],[.32,0]].map(([dx])=>[x+dx,.48,z+b.h*.45,.16,.96,.15]).concat([[x,.74,z+b.h*.45,.98,.16,.16]]));
      if(b.kind==='workshop'&&s.community.technologies.length)
        batch(b.id+' implements','flake',0x72c6d3,[[x-.45,.9,z+b.h*.43,.3,.16,.24],[x-.12,.9,z+b.h*.43,.3,.16,.24]]);
      if(b.kind==='market'){
        const sacks=Math.min(12,Math.ceil((stock?.pantry ?? s.community.pantry)/3));
        batch(b.id+' pantry','flake',0xe9be78,Array.from({length:sacks},(_,i)=>
          [x-.48+(i%4)*.3,.18+Math.floor(i/8)*.25,z+b.h*.4+Math.floor(i%8/4)*.26,.2,.24,.19]));
        if(s.community.ballot)batch(b.id+' ballot box','block',0x416888,[[x,.34,z-.7,.6,.68,.48],[x,.76,z-.7,.42,.14,.25]]);
        if(s.community.sharing_custom)batch(b.id+' market flags','crown',0xe6b34c,[[-1],[1]].map(([v])=>[x+v*b.w*.29,2.05,z,.32,.4,.32]));
      }
      if(b.kind==='home'&&s.community.sheltered)
        batch(b.id+' firewood','stalk',0x865331,Array.from({length:4},(_,i)=>[x-.48+i*.2,.22,z+b.h*.37,.23,.44,.23]));
      if(b.kind==='quarry')batch(b.id+' stone piles','flake',0xc3c9ce,Array.from({length:7},(_,i)=>
        [x+random(i)-.5,.2,z+random(i+40)-.5,.32,.28,.39]));
    }
  }
  function animate(now,s) {
    const t=now*.001;
    const strike=s.hazards?.strike;
    const key=strike ? [strike.tick,strike.x,strike.y].join(':') : '';
    if(key!==lastStrike){
      lastStrike=key;
      flashUntil=strike&&s.tick-strike.tick<=2 ? now+480 : 0;
      if(flashUntil){
        const {x,y}=strike;
        bolt.geometry.dispose();
        bolt.geometry=new T.BufferGeometry().setFromPoints([
          [x+.56,8,y-.1],[x+.06,6,y+.38],[x+.45,5.4,y+.08],
          [x-.32,3.8,y+.27],[x+.08,3.45,y-.2],[x-.39,1.6,y+.05],[x,.12,y]
        ].map(point=>new T.Vector3(...point)));
        flash.position.set(x,4,y);
      }
    }
    const flashAmount=Math.max(0,(flashUntil-now)/480);
    bolt.visible=flashAmount>0;
    bolt.material.opacity=flashAmount;
    flash.intensity=13*flashAmount;
    for(const [name,cloud] of batches){
      if(name!=='hurricane debris'&&name!=='hurricane wind bands')continue;
      const debris=name==='hurricane debris';
      for(let i=0;i<cloud.count;i++){
        const wave=t*1.7+i*.93;
        const x=(width+((i*3.21+t*(debris?7:12))%width))%width;
        const z=(i*2.71+Math.sin(wave)*1.3+depth)%depth;
        const y=(debris?.4:.7)+(1+Math.sin(wave))*(debris?.85:.62);
        dummy.position.set(x-.5,y,z-.5);
        dummy.rotation.set(debris?wave:0,debris?wave*.67:-.24,debris?wave*.49:-.07);
        dummy.scale.set(debris?.23:2.7,debris?.14:.028,debris?.16:.033);
        dummy.updateMatrix();cloud.setMatrixAt(i,dummy.matrix);
      }
      cloud.instanceMatrix.needsUpdate=true;
    }
    for(const name of ['lightning fires','fire smoke']){
      const cloud=batches.get(name);
      if(!cloud)continue;
      const smoke=name==='fire smoke';
      for(let i=0;i<cloud.count;i++){
        const fire=fireSites[Math.floor(i/7)];
        const phase=(i*.147+t*(smoke?.41:2.6))%1;
        const angle=i*2.399+t;
        dummy.position.set(fire.x+Math.cos(angle)*.32+phase*(smoke?.63:0),
          .2+phase*(smoke?2.6:1.02),fire.y+Math.sin(angle)*.32);
        dummy.rotation.set(0,angle,0);
        dummy.scale.setScalar(smoke?.16+phase*.32:.35-phase*.24);
        dummy.updateMatrix();cloud.setMatrixAt(i,dummy.matrix);
      }
      cloud.instanceMatrix.needsUpdate=true;
    }
    for(const [name,drops] of precipitation){
      const snow=name==='snow';
      const offset=snow?0:2.7;
      for(let i=0;i<drops.count;i++){
        const h=6-((i*.637+t*(snow?.85:windy?6.9:4.6))%6);
        dummy.position.set((i*7.791+offset+(windy&&!snow?t*8:0))%width-.5+Math.sin(i+t)*.14,h,(i*4.371+offset)%depth-.5);
        dummy.rotation.set(0,0,snow?0:windy?-.82:-.17);
        dummy.scale.setScalar(snow?.055:.023);if(!snow)dummy.scale.y=.33;
        dummy.updateMatrix();drops.setMatrixAt(i,dummy.matrix);
      }
      drops.instanceMatrix.needsUpdate=true;
    }
  }
  return {rebuild,animate};
}

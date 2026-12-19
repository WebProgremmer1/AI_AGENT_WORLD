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
  function build(s) {
    if(terrain)scene.remove(terrain);
    terrain=new T.Group();scene.add(terrain);
    const part=(...args)=>mesh(terrain,...args), box=(...args)=>part('box',...args);
    box(0x997147,s.width/2-.5,-.63,s.height/2-.5,s.width,1.12,s.height);
    box(0xa7be73,s.width/2-.5,-.11,s.height/2-.5,s.width,.22,s.height);
    const market=s.buildings.find(b=>b.kind==='market');
    for(const b of s.buildings){
      const x=b.x+(b.w-1)/2,z=b.y+(b.h-1)/2;
      if(market){
        const [a,c]=b.door,[u,v]=market.door;
        box(0xdabc87,(a+u)/2,.012,c,Math.abs(a-u)+.55,.025,.55);
        box(0xdabc87,u,.014,(c+v)/2,.55,.025,Math.abs(c-v)+.55);
      }
      if(b.kind==='forest'){
        for(let i=0;i<b.w*b.h;i++){
          const a=b.x+i%b.w,z1=b.y+Math.floor(i/b.w);
          if(a===b.door[0]&&z1===b.door[1])continue;
          box(0x755438,a,.5,z1,.22,1,.22);
          part('cone',i%2?0x397455:0x498354,a,1.25,z1,1.35,1.95,1.35);
          part('cone',0x629552,a,1.96,z1,.9,1.35,.9);
        }
      }else if(b.kind==='farm'){
        box(0x987144,x,.06,z,b.w-.12,.12,b.h-.12);
        for(let i=0;i<b.w*3;i++) for(let j=0;j<b.h;j++)
          part('cone',i%3?0xeac054:0xf4d777,b.x-.29+i/3,.35,b.y+j,.29,.63,.69);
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
        const roof=part('roof',forge?0x545e6c:0xb85b41,x,1.64,z,w*1.02,d+.45,1.14);
        roof.rotation.x=Math.PI/2;
        box(0x754b32,x,.39,z+d/2+.02,.45,.78,.09);
        box(0xffc46a,x+w*.31,.88,z+d/2+.02,.28,.34,.09);
        box(0x716957,x+w*.27,1.82,z-.2,.32,1.4,.36);
        if(forge)box(0xff9442,x+w*.35,.4,z+d/2+.13,.46,.45,.24);
      }
    }
    for(const o of s.obstacles){
      const x=o.x+(o.w-1)/2,z=o.y+(o.h-1)/2;
      if(o.kind==='water')box(0x69b4bf,x,.055,z,o.w,.1,o.h);
      else part('ball',0x929893,x,.25,z,o.w,.83,o.h);
    }
  }
  function citizen(c){
    const root=new T.Group();scene.add(root);
    const piece=(...args)=>mesh(root,...args);
    const legs=[-.095,.095].map(x=>piece('box',0x494c48,x,.15,0,.135,.29,.16));
    piece('cylinder',c.color,0,.47,0,.43,.44,.34);
    piece('ball',0xd8a275,0,.81,0,.36,.4,.37);
    piece('cylinder',c.occupation==='farmer'?0xdfb957:0x674c3e,0,.95,0,.4,.12,.38);
    const arms=[-.235,.235].map(x=>piece('box',c.color,x,.52,0,.12,.29,.14));
    const ring=new T.Mesh(new T.RingGeometry(.31,.39,24),new T.MeshBasicMaterial({color:0xffcf49,side:T.DoubleSide}));
    ring.rotation.x=-Math.PI/2;ring.position.y=.035;root.add(ring);
    root.userData.id=c.id;return {root,legs,arms,ring};
  }
  function draw(s,pos,id,now){
    selected=id; lastFrame=s;
    const key=JSON.stringify([s.width,s.height,s.buildings,s.obstacles]);
    if(signature!==key){signature=key;build(s);}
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
      p.legs.forEach((leg,i)=>leg.rotation.x=c.activity==='moving'?swing*(i?-.52:.52):0);
      p.arms.forEach((arm,i)=>arm.rotation.x=c.activity==='working'?-.7+swing*.65:c.activity==='moving'?swing*(i?.35:-.35):0);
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
    if(hit)inspect(hit.object.parent.userData.id);
  };
  return {draw,command};
}

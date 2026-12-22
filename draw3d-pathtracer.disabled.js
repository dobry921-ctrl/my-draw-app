/*
 * Dobry Master - PBR interior renderer adapter.
 * Rendering architecture inspired by Nurygus/pbr_demo_3d (MIT):
 * HDR environment, physically based materials, soft shadows and SSAO postprocessing.
 * The room geometry and ceiling fixtures are generated from the user's own blueprint.
 */
import * as THREE from 'three';
import { RGBELoader } from 'three/addons/loaders/RGBELoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { SSAOPass } from 'three/addons/postprocessing/SSAOPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

let state = null;
const CDN_HDR = 'https://nurygus.github.io/pbr_demo_3d/textures/hdri/kloofendal_48d_partly_cloudy_puresky_256.hdr';

function canvasTexture(kind, size = 1024) {
  const c = document.createElement('canvas'); c.width = c.height = size;
  const g = c.getContext('2d');
  if (kind === 'wood') {
    g.fillStyle = '#b58b5e'; g.fillRect(0,0,size,size);
    const plankH = 128, plankW = 320;
    for (let y=0, row=0; y<size; y+=plankH,row++) {
      let x = row % 2 ? -plankW/2 : 0;
      while (x < size) {
        const seed = Math.sin((row+3)*91.7 + (x+5)*0.17);
        const r = Math.round(154 + seed*15), gg = Math.round(111 + seed*13), b = Math.round(70 + seed*9);
        g.fillStyle = `rgb(${r},${gg},${b})`; g.fillRect(x+2,y+2,plankW-4,plankH-4);
        g.fillStyle = 'rgba(48,31,19,.28)'; g.fillRect(x,y,2,plankH); g.fillRect(x,y,plankW,2);
        g.fillStyle = 'rgba(255,235,202,.10)'; g.fillRect(x+5,y+5,plankW-10,2);
        for (let k=0;k<42;k++) {
          const yy=y+Math.random()*plankH, xx=x+Math.random()*plankW;
          const len=12+Math.random()*100;
          g.strokeStyle = Math.random()>.5?'rgba(62,38,20,.12)':'rgba(255,231,194,.10)';
          g.lineWidth=.5+Math.random()*1.4; g.beginPath(); g.moveTo(xx,yy); g.bezierCurveTo(xx+len*.25,yy-2,xx+len*.7,yy+2,xx+len,yy); g.stroke();
        }
        x += plankW;
      }
    }
  } else if (kind === 'plaster') {
    g.fillStyle = '#e4e0d8'; g.fillRect(0,0,size,size);
    for (let i=0;i<28000;i++) {
      const v = Math.random()>.5 ? 255 : 80;
      g.fillStyle = `rgba(${v},${v-3},${v-8},${Math.random()*.08})`;
      const s = Math.random()*2.5; g.fillRect(Math.random()*size,Math.random()*size,s,s);
    }
    for (let i=0;i<160;i++) {
      g.strokeStyle='rgba(100,94,84,.035)'; g.lineWidth=1+Math.random()*2;
      g.beginPath(); const x=Math.random()*size,y=Math.random()*size; g.moveTo(x,y); g.lineTo(x+Math.random()*80-40,y+Math.random()*80-40); g.stroke();
    }
  } else if (kind === 'fabric') {
    g.fillStyle='#b9b0a4'; g.fillRect(0,0,size,size);
    for(let i=0;i<size;i+=3){g.strokeStyle='rgba(255,255,255,.10)';g.lineWidth=1;g.beginPath();g.moveTo(i,0);g.lineTo(i,size);g.stroke();}
    for(let i=0;i<size;i+=3){g.strokeStyle='rgba(60,52,44,.07)';g.lineWidth=1;g.beginPath();g.moveTo(0,i);g.lineTo(size,i);g.stroke();}
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.wrapS=t.wrapT=THREE.RepeatWrapping; t.anisotropy=8; t.needsUpdate=true; return t;
}
function makeNormalLike(source, strength=0.5) {
  const c=document.createElement('canvas'); c.width=c.height=256; const g=c.getContext('2d');
  g.fillStyle='rgb(128,128,255)';g.fillRect(0,0,256,256);
  for(let i=0;i<8000;i++) { const x=Math.random()*256,y=Math.random()*256,v=128+(Math.random()-.5)*70*strength; g.fillStyle=`rgb(${v},${v},255)`;g.fillRect(x,y,1.5,1.5); }
  const t=new THREE.CanvasTexture(c);t.wrapS=t.wrapT=THREE.RepeatWrapping;t.repeat.copy(source.repeat);return t;
}
function makeMaterials(maxAniso) {
  const wood=canvasTexture('wood'), plaster=canvasTexture('plaster'), fabric=canvasTexture('fabric');
  [wood,plaster,fabric].forEach(t=>t.anisotropy=maxAniso);
  return {
    floor:new THREE.MeshStandardMaterial({map:wood,normalMap:makeNormalLike(wood,.45),roughness:.56,metalness:0,normalScale:new THREE.Vector2(.42,.42)}),
    wall:new THREE.MeshStandardMaterial({map:plaster,normalMap:makeNormalLike(plaster,.35),normalScale:new THREE.Vector2(.28,.28),roughness:.88,metalness:0}),
    ceiling:new THREE.MeshPhysicalMaterial({color:0xf4f2ed,roughness:.82,metalness:0,clearcoat:.12,clearcoatRoughness:.6,envMapIntensity:1.15,side:THREE.DoubleSide}),
    fabric:new THREE.MeshStandardMaterial({map:fabric,roughness:.94,metalness:0}),
    woodDark:new THREE.MeshStandardMaterial({color:0x62452f,roughness:.48,metalness:0}),
    woodLight:new THREE.MeshStandardMaterial({color:0xb18a5e,roughness:.48,metalness:0}),
    metal:new THREE.MeshStandardMaterial({color:0x777a7c,roughness:.27,metalness:.82}),
    black:new THREE.MeshStandardMaterial({color:0x17191b,roughness:.35,metalness:.35}),
    glass:new THREE.MeshPhysicalMaterial({color:0xdce9ef,roughness:.08,metalness:0,transmission:.72,thickness:.02,transparent:true,opacity:.55,side:THREE.DoubleSide}),
    emissive:new THREE.MeshStandardMaterial({color:0xfff3d7,emissive:0xffe4b2,emissiveIntensity:1.8,roughness:.24})
  };
}
function withTimeout(promise, ms, label) { return Promise.race([promise,new Promise((_,reject)=>setTimeout(()=>reject(new Error(label+' timeout')),ms))]); }
async function loadReferencePBRTextures(mats, maxAniso) {
  const base='https://nurygus.github.io/pbr_demo_3d/';
  const loader=new THREE.TextureLoader();
  const load=async(path,colorSpace)=>{const t=await loader.loadAsync(base+path);t.wrapS=t.wrapT=THREE.RepeatWrapping;t.anisotropy=maxAniso;if(colorSpace)t.colorSpace=colorSpace;return t;};
  const extract=(packed,channel)=>{const c=document.createElement('canvas');c.width=packed.image.width;c.height=packed.image.height;const g=c.getContext('2d');g.drawImage(packed.image,0,0);const d=g.getImageData(0,0,c.width,c.height),a=d.data;const idx={r:0,g:1,b:2}[channel];for(let i=0;i<a.length;i+=4){const v=a[i+idx];a[i]=a[i+1]=a[i+2]=v;a[i+3]=255;}g.putImageData(d,0,0);const t=new THREE.CanvasTexture(c);t.wrapS=t.wrapT=THREE.RepeatWrapping;t.anisotropy=maxAniso;t.colorSpace=THREE.NoColorSpace;return t;};
  try {
    const [fd,fn,fa,wn,wa]=await withTimeout(Promise.all([
      load('textures/laminate_floor_02/laminate_floor_02_diff_1k.jpg',THREE.SRGBColorSpace),
      load('textures/laminate_floor_02/laminate_floor_02_nor_gl_1k.jpg',THREE.NoColorSpace),
      load('textures/laminate_floor_02/laminate_floor_02_arm_1k.jpg',THREE.NoColorSpace),
      load('textures/concrete_wall_006/concrete_wall_006_nor_gl_512.jpg',THREE.NoColorSpace),
      load('textures/concrete_wall_006/concrete_wall_006_arm_512.jpg',THREE.NoColorSpace)
    ]),7000,'PBR texture loading');
    const floorARM=await new Promise((resolve,reject)=>{try{resolve({ao:extract(fa,'r'),rough:extract(fa,'g'),metal:extract(fa,'b')});}catch(e){reject(e);}});
    const wallARM=await new Promise((resolve,reject)=>{try{resolve({ao:extract(wa,'r'),rough:extract(wa,'g'),metal:extract(wa,'b')});}catch(e){reject(e);}});
    mats.floor.map=fd;mats.floor.normalMap=fn;mats.floor.roughnessMap=floorARM.rough;mats.floor.metalnessMap=floorARM.metal;mats.floor.aoMap=floorARM.ao;mats.floor.aoMapIntensity=.55;mats.floor.roughness=1;mats.floor.metalness=1;[fd,fn,floorARM.rough,floorARM.metal,floorARM.ao].forEach(t=>t.repeat.set(2,2));
    mats.wall.normalMap=wn;mats.wall.roughnessMap=wallARM.rough;mats.wall.metalnessMap=wallARM.metal;mats.wall.aoMap=wallARM.ao;mats.wall.aoMapIntensity=.45;mats.wall.roughness=1;mats.wall.metalness=1;[wn,wallARM.rough,wallARM.metal,wallARM.ao].forEach(t=>t.repeat.set(4,4));
    mats.floor.needsUpdate=true;mats.wall.needsUpdate=true;
    return true;
  } catch(e) { console.warn('Reference PBR textures unavailable; procedural PBR materials remain active.',e); return false; }
}
async function loadReferenceFurniture(group, bounds, fit) {
  const loader=new GLTFLoader();const base='https://nurygus.github.io/pbr_demo_3d/models/';
  const specs=[['chair.glb',-.52,-.50,.82],['lauters.glb',.78,-.48,.72]];
  await Promise.all(specs.map(async([file,x,z,scale])=>{try{const gltf=await withTimeout(loader.loadAsync(base+file),6000,'GLB '+file);const root=gltf.scene;root.scale.setScalar(scale*fit);root.position.set((bounds.minX+bounds.maxX)/2+x*fit,0,(bounds.minZ+bounds.maxZ)/2+z*fit);root.traverse(o=>{if(o.isMesh){o.castShadow=true;o.receiveShadow=true;}});group.add(root);}catch(e){console.warn('Reference model unavailable:',file,e);}}));
}
function polygonArea(poly) { let a=0; for(let i=0;i<poly.length;i++){const p=poly[i],q=poly[(i+1)%poly.length];a+=p.x*q.z-q.x*p.z;}return a*.5; }
function pointInPolygon(p, poly) { let inside=false; for(let i=0,j=poly.length-1;i<poly.length;j=i++){const a=poly[i],b=poly[j];if(((a.z>p.z)!==(b.z>p.z))&&(p.x<(b.x-a.x)*(p.z-a.z)/(b.z-a.z+1e-9)+a.x))inside=!inside;}return inside; }
function shapeFromPolygon(poly) { const s=new THREE.Shape(); poly.forEach((p,i)=>i?s.lineTo(p.x,p.z):s.moveTo(p.x,p.z));s.closePath();return s; }
function addBox(group, mats, name, size, pos, mat, rotY=0, cast=true) { const m=new THREE.Mesh(new THREE.BoxGeometry(size[0],size[1],size[2]),mat);m.name=name;m.position.set(pos[0],pos[1],pos[2]);m.rotation.y=rotY;m.castShadow=cast;m.receiveShadow=true;group.add(m);return m; }
function addCylinder(group, name, r1,r2,h,pos,mat,segments=24) {const m=new THREE.Mesh(new THREE.CylinderGeometry(r1,r2,h,segments),mat);m.name=name;m.position.set(...pos);m.castShadow=true;m.receiveShadow=true;group.add(m);return m;}
function edgeInfo(poly,i) { const a=poly[i],b=poly[(i+1)%poly.length],dx=b.x-a.x,dz=b.z-a.z,len=Math.hypot(dx,dz);return {a,b,dx,dz,len,angle:Math.atan2(dz,dx),nx:-dz/(len||1),nz:dx/(len||1),i}; }
function addWallPiece(group,mats,e,t0,t1,y0,y1,thickness=.11) {
  if(t1<=t0||y1<=y0)return;
  const len=e.len*(t1-t0), mid=(t0+t1)/2;
  const x=e.a.x+e.dx*mid,z=e.a.z+e.dz*mid;
  const wallGeo=new THREE.BoxGeometry(len,y1-y0,thickness);wallGeo.setAttribute('uv2',new THREE.BufferAttribute(new Float32Array(wallGeo.attributes.uv.array),2));
  const mesh=new THREE.Mesh(wallGeo,mats.wall.clone());
  ['map','normalMap','roughnessMap','metalnessMap','aoMap'].forEach(k=>{if(mesh.material[k]){mesh.material[k]=mesh.material[k].clone();mesh.material[k].repeat.set(Math.max(1,len/1.15),Math.max(1,(y1-y0)/1.25));}})
  mesh.position.set(x,(y0+y1)/2,z);mesh.rotation.y=-e.angle;mesh.castShadow=true;mesh.receiveShadow=true;mesh.userData.isWall=true;group.add(mesh);
  // skirting board along floor
  const sk=new THREE.Mesh(new THREE.BoxGeometry(len,.085,.025),mats.ceiling);sk.position.set(x,.045,z);sk.rotation.y=-e.angle;sk.castShadow=true;sk.receiveShadow=true;group.add(sk);
}
function buildRoom(group,mats,poly,height,windowEdges,doorEdge) {
  if(poly.length<3)return;
  if(polygonArea(poly)<0)poly=poly.slice().reverse();
  const floorGeo=new THREE.ShapeGeometry(shapeFromPolygon(poly),Math.max(2,poly.length));floorGeo.rotateX(-Math.PI/2);
  // ShapeGeometry's UVs are in local XY; after rotation they tile by actual room dimensions.
  floorGeo.setAttribute('uv2',new THREE.BufferAttribute(new Float32Array(floorGeo.attributes.uv.array),2));
  const floor=new THREE.Mesh(floorGeo,mats.floor);floor.name='PBR Floor';floor.receiveShadow=true;floor.castShadow=false;group.add(floor);
  const ceilGeo=new THREE.ShapeGeometry(shapeFromPolygon(poly),Math.max(2,poly.length));ceilGeo.rotateX(-Math.PI/2);
  const ceil=new THREE.Mesh(ceilGeo,mats.ceiling);ceil.position.y=height;ceil.material.side=THREE.DoubleSide;ceil.name='Ceiling';ceil.receiveShadow=true;group.add(ceil);
  const wallT=.12;
  for(let i=0;i<poly.length;i++) {
    const e=edgeInfo(poly,i); if(e.len<.12)continue;
    if(windowEdges.has(i)) {
      const t0=.24,t1=.76, y0=.12,y1=Math.min(height-.12,2.35);
      addWallPiece(group,mats,e,0,t0,0,height,wallT);addWallPiece(group,mats,e,t1,1,0,height,wallT);
      addWallPiece(group,mats,e,t0,t1,0,y0,wallT);addWallPiece(group,mats,e,t0,t1,y1,height,wallT);
      // dark aluminum frame, glass, mullions
      const mid=(t0+t1)/2, wx=e.a.x+e.dx*mid,wz=e.a.z+e.dz*mid, ww=e.len*(t1-t0), wh=y1-y0;
      const glass=new THREE.Mesh(new THREE.PlaneGeometry(ww-.06,wh-.06),mats.glass);glass.position.set(wx,y0+wh/2,wz);glass.rotation.y=-e.angle;glass.castShadow=false;glass.receiveShadow=true;group.add(glass);
      const frameMat=mats.metal;
      for(const t of [t0,t1]){const x=e.a.x+e.dx*t,z=e.a.z+e.dz*t;const f=new THREE.Mesh(new THREE.BoxGeometry(.035,wh,.055),frameMat);f.position.set(x,y0+wh/2,z);f.rotation.y=-e.angle;group.add(f);}
      const top=new THREE.Mesh(new THREE.BoxGeometry(ww,.035,.055),frameMat);top.position.set(wx,y1,wz);top.rotation.y=-e.angle;group.add(top);
      const sill=new THREE.Mesh(new THREE.BoxGeometry(ww,.045,.08),mats.ceiling);sill.position.set(wx,y0,wz);sill.rotation.y=-e.angle;group.add(sill);
      const mullion=new THREE.Mesh(new THREE.BoxGeometry(.025,wh,.05),frameMat);mullion.position.set(wx,y0+wh/2,wz);mullion.rotation.y=-e.angle;group.add(mullion);
    } else if(i===doorEdge) {
      const t0=.27,t1=.55,dh=2.08;
      addWallPiece(group,mats,e,0,t0,0,height,wallT);addWallPiece(group,mats,e,t1,1,0,height,wallT);addWallPiece(group,mats,e,t0,t1,dh,height,wallT);
      const mid=(t0+t1)/2,dx=e.a.x+e.dx*mid,dz=e.a.z+e.dz*mid,w=e.len*(t1-t0);
      const door=new THREE.Mesh(new THREE.BoxGeometry(w-.035,dh-.025,.045),mats.woodDark);door.position.set(dx,dh/2,dz);door.rotation.y=-e.angle;door.castShadow=true;group.add(door);
      const handle=addCylinder(group,'Door handle',.018,.018,.13,[dx+e.nx*.045,1.02,dz+e.nz*.045],mats.metal,12);handle.rotation.z=Math.PI/2;
    } else addWallPiece(group,mats,e,0,1,0,height,wallT);
  }
}
function addFurniture(group,mats,bounds) {
  const w=bounds.maxX-bounds.minX,d=bounds.maxZ-bounds.minZ,cx=(bounds.minX+bounds.maxX)/2,cz=(bounds.minZ+bounds.maxZ)/2;
  const scale=Math.max(.55,Math.min(1.2,Math.min(w/3.8,d/3.8)));
  // Rug with woven texture
  const rug=new THREE.Mesh(new THREE.PlaneGeometry(1.9*scale,1.35*scale),new THREE.MeshStandardMaterial({color:0xb8afa2,roughness:1,side:THREE.DoubleSide}));rug.rotation.x=-Math.PI/2;rug.position.set(cx,.012,cz+.05*scale);rug.receiveShadow=true;group.add(rug);
  // Sofa: wooden plinth, upholstered base, back and three cushions
  const sofaZ=cz-d*.18, sofaW=Math.min(2.2*scale,w*.64), sofaD=.82*scale;
  addBox(group,mats,'Sofa plinth',[sofaW,.16*scale,sofaD],[cx,.18*scale,sofaZ],mats.woodDark);
  addBox(group,mats,'Sofa seat',[sofaW,.28*scale,sofaD*.94],[cx,.39*scale,sofaZ],mats.fabric);
  addBox(group,mats,'Sofa back',[sofaW,.62*scale,.18*scale],[cx,.78*scale,sofaZ-sofaD*.39],mats.fabric);
  for(let i=0;i<3;i++)addBox(group,mats,'Sofa cushion '+i,[sofaW/3-.025,.11*scale,sofaD*.58],[cx-sofaW/3+sofaW/6,.58*scale,sofaZ+.02*scale],mats.fabric);
  for(let s of [-1,1]){addBox(group,mats,'Sofa arm',[.16*scale,.48*scale,sofaD],[cx+s*(sofaW/2-.08*scale),.48*scale,sofaZ],mats.fabric);}
  // Coffee table, legs and top
  const tableZ=cz+d*.20;
  for(let x of [-.48,.48])for(let z of [-.28,.28])addBox(group,mats,'Coffee table leg',[.045,.34,.045],[cx+x*scale,.18,tableZ+z*scale],mats.metal);
  addBox(group,mats,'Coffee table top',[1.12*scale,.07,.72*scale],[cx,.38,tableZ],mats.woodLight);
  // Media console and TV at far wall
  const tvZ=bounds.minZ+.16;
  addBox(group,mats,'Media console',[Math.min(1.8*scale,w*.55),.36,.34],[cx,.22,tvZ+.16],mats.woodDark);
  addBox(group,mats,'Television frame',[Math.min(1.55*scale,w*.48),.88,.07],[cx,1.25,tvZ+.18],mats.black);
  addBox(group,mats,'Television screen',[Math.min(1.48*scale,w*.46),.80,.012],[cx,1.25,tvZ+.138],new THREE.MeshBasicMaterial({color:0x17222a}));
  // Floor lamp
  const lampX=cx+w*.34,lampZ=cz-d*.20;
  addCylinder(group,'Floor lamp stem',.018,.018,1.45,[lampX,.73,lampZ],mats.metal,12);
  addCylinder(group,'Floor lamp base',.24,.24,.035,[lampX,.018,lampZ],mats.black,24);
  const shade=new THREE.Mesh(new THREE.CylinderGeometry(.18,.28,.32,32,1,true),mats.fabric);shade.position.set(lampX,1.52,lampZ);group.add(shade);
  const lamp=new THREE.PointLight(0xffd9a6,10,4,2);lamp.position.set(lampX,1.42,lampZ);lamp.castShadow=false;group.add(lamp);
}
function addCurtains(group,mats,e,height,dataCurtainColor) {
  const mid=(t)=>({x:e.a.x+e.dx*t,z:e.a.z+e.dz*t});
  const clothMat=mats.fabric.clone();clothMat.color.set(dataCurtainColor||0xc4b7a5);clothMat.side=THREE.DoubleSide;
  for(const [t0,t1] of [[.04,.22],[.78,.96]]) {
    const verts=[],idx=[];const seg=24;
    for(let i=0;i<=seg;i++){const u=i/seg,t=t0+(t1-t0)*u,p=mid(t),fold=Math.sin(u*Math.PI*12)*.025;for(let j=0;j<2;j++){verts.push(p.x+e.nx*(.10+fold),.12+(height-.25)*j,p.z+e.nz*(.10+fold));}}
    for(let i=0;i<seg;i++){const a=i*2;idx.push(a,a+1,a+2,a+1,a+3,a+2);}
    const geo=new THREE.BufferGeometry();geo.setAttribute('position',new THREE.Float32BufferAttribute(verts,3));geo.setIndex(idx);geo.computeVertexNormals();const mesh=new THREE.Mesh(geo,clothMat);mesh.castShadow=true;mesh.receiveShadow=true;mesh.userData.isCurtain=true;group.add(mesh);
  }
  const rail=new THREE.Mesh(new THREE.CylinderGeometry(.012,.012,e.len,12),mats.metal);rail.rotation.z=Math.PI/2;rail.rotation.y=-e.angle;rail.position.set((e.a.x+e.b.x)/2,height-.09,(e.a.z+e.b.z)/2);group.add(rail);
}
function makeLightFixture(group,mats,fixture,origin,scale,height,lightObjects) {
  let type=String(fixture.type||'').toLowerCase();if(type==='strip'&&/трек|track/i.test(String(fixture.material||fixture.name||'')))type='track';
  const cmToWorld=p=>({x:(p.x-origin.cx)/100*scale,z:(p.y-origin.cy)/100*scale});
  const y=height-.035;
  if((type==='strip'||type==='track')&&Array.isArray(fixture.points)&&fixture.points.length>=2){
    const pts=fixture.points.map(cmToWorld);const curve=new THREE.CatmullRomCurve3(pts.map(p=>new THREE.Vector3(p.x,y,p.z)));const tube=new THREE.Mesh(new THREE.TubeGeometry(curve,Math.max(16,pts.length*10),type==='track'?.018:.012,8,false),mats.emissive.clone());group.add(tube);tube.userData.fixtureType=type;
    const n=Math.min(8,Math.max(2,Math.ceil(curve.getLength()*2)));for(let i=0;i<n;i++){const p=curve.getPoint((i+.5)/n);const l=new THREE.PointLight(0xfff0d2,2.1,2.6,2);l.position.copy(p);group.add(l);lightObjects.push({type,light:l,mesh:tube,base:2.1});}
    return;
  }
  if(type==='cornice'||type==='floating') { const edgePoly=origin.polygons?.[0],ei=Number(fixture.edge_index);if(edgePoly&&Number.isInteger(ei)&&edgePoly[ei]){const e=edgeInfo(edgePoly,ei);const rail=new THREE.Mesh(new THREE.TubeGeometry(new THREE.LineCurve3(new THREE.Vector3(e.a.x,y-.08,e.a.z),new THREE.Vector3(e.b.x,y-.08,e.b.z)),Math.max(8,Math.ceil(e.len*12)),.012,6,false),mats.emissive.clone());group.add(rail);const n=Math.min(7,Math.max(2,Math.ceil(e.len*1.3)));for(let i=0;i<n;i++){const t=(i+.5)/n,l=new THREE.PointLight(0xffe8c9,1.4,2.2,2);l.position.set(e.a.x+e.dx*t,y-.10,e.a.z+e.dz*t);group.add(l);lightObjects.push({type,light:l,mesh:rail,base:1.4});}}return; }
  if(fixture.x==null||fixture.y==null)return;const p=cmToWorld({x:fixture.x,y:fixture.y});
  if(type==='spot'||type==='light_point'||type==='light'||type==='point'){
    const disk=new THREE.Mesh(new THREE.CylinderGeometry(.075,.09,.035,32),mats.metal);disk.position.set(p.x,y-.025,p.z);disk.castShadow=true;group.add(disk);
    const glass=new THREE.Mesh(new THREE.CircleGeometry(.055,32),mats.emissive.clone());glass.rotation.x=-Math.PI/2;glass.position.set(p.x,y-.045,p.z);group.add(glass);
    const l=type==='spot'?new THREE.SpotLight(0xfff1d6,22,5,Math.PI/4,.62,1.5):new THREE.PointLight(0xfff3df,8,3.5,2);
    l.position.set(p.x,y-.08,p.z);if(l.target){l.target.position.set(p.x,.1,p.z);group.add(l.target);}l.castShadow=false;group.add(l);lightObjects.push({type:type==='light'?'light_point':type,light:l,mesh:glass,base:l.intensity});
  } else if(type==='chandelier'){
    const ring=new THREE.Mesh(new THREE.TorusGeometry(.28,.025,10,48),mats.metal);ring.rotation.x=Math.PI/2;ring.position.set(p.x,y-.20,p.z);ring.castShadow=true;group.add(ring);
    addCylinder(group,'Chandelier stem',.025,.025,.35,[p.x,y-.16,p.z],mats.metal,12);
    for(let i=0;i<5;i++){const a=i*Math.PI*2/5;const x=p.x+Math.cos(a)*.28,z=p.z+Math.sin(a)*.28;const bulb=new THREE.Mesh(new THREE.SphereGeometry(.055,16,12),mats.emissive.clone());bulb.position.set(x,y-.24,z);group.add(bulb);const l=new THREE.PointLight(0xffe7bf,4.2,3.2,2);l.position.set(x,y-.28,z);group.add(l);lightObjects.push({type:'chandelier',light:l,mesh:bulb,base:4.2});}
  }
}
function addLightingControls(host, lights, renderer, scene, roomGroup, mats, data) {
  const panel=document.createElement('div');panel.className='dm-pbr-controls';panel.innerHTML=`<div class="dm-pbr-head">СЦЕНА <span>● PBR</span></div><div class="dm-pbr-row"><button data-mode="day" class="active">☀ День</button><button data-mode="night">☾ Вечер</button></div><div class="dm-pbr-row"><button data-lights="all" class="active">💡 Свет включён</button><button data-lights="off">Свет выключен</button></div><div class="dm-pbr-types"></div><div class="dm-pbr-row"><button data-ceiling="toggle">Потолок: вкл.</button><button data-side="toggle">Вид сбоку</button></div><div class="dm-pbr-colors"><label>Стены <input type="color" data-color="wall" value="#e4e0d8"></label><label>Пол <input type="color" data-color="floor" value="#b58b5e"></label></div><div class="dm-pbr-quality">Качество: <b></b></div>`;
  const style=document.createElement('style');style.textContent=`.dm-pbr-controls{position:absolute;z-index:20;right:12px;top:12px;width:218px;padding:10px;border:1px solid rgba(255,255,255,.18);border-radius:14px;background:rgba(18,22,27,.72);backdrop-filter:blur(14px);color:#fff;font:12px system-ui;box-shadow:0 8px 28px #0005}.dm-pbr-head{font-weight:800;letter-spacing:1px;margin-bottom:8px}.dm-pbr-head span{float:right;color:#c7d8c0}.dm-pbr-row{display:flex;gap:5px;margin:5px 0}.dm-pbr-controls button{flex:1;border:1px solid #ffffff2b;border-radius:8px;background:#ffffff12;color:#fff;padding:7px 5px;font-size:11px}.dm-pbr-controls button.active{background:#d2b58a;color:#171717;border-color:#d2b58a}.dm-pbr-types{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px}.dm-pbr-types button{flex:1 0 44%;}.dm-pbr-colors{display:flex;gap:8px;margin-top:8px}.dm-pbr-colors label{display:flex;align-items:center;justify-content:space-between;gap:5px;flex:1;color:#d8dbe0;font-size:10px}.dm-pbr-colors input{width:30px;height:24px;padding:0;border:0;background:transparent}.dm-pbr-quality{font-size:10px;color:#c7cbd0;margin-top:7px}.dm-pbr-joystick{position:absolute;z-index:15;left:22px;bottom:26px;width:112px;height:112px;border-radius:50%;background:radial-gradient(circle,#ffffff24,#ffffff0b);border:1px solid #ffffff40;touch-action:none}.dm-pbr-stick{position:absolute;left:36px;top:36px;width:40px;height:40px;border-radius:50%;background:#ffffffbd;box-shadow:0 3px 12px #0008;pointer-events:none}.dm-pbr-look{position:absolute;z-index:12;inset:0 0 0 45%;touch-action:none}.dm-pbr-hint{position:absolute;z-index:14;left:150px;bottom:32px;color:#fff9;font:11px system-ui;text-shadow:0 1px 4px #000;pointer-events:none}@media(max-width:600px){.dm-pbr-controls{width:176px;right:7px;top:7px;padding:7px}.dm-pbr-controls button{font-size:10px;padding:6px 3px}.dm-pbr-joystick{width:100px;height:100px;left:14px;bottom:20px}.dm-pbr-stick{left:30px;top:30px}.dm-pbr-hint{left:125px;bottom:22px;max-width:110px}}`;
  host.appendChild(style);host.appendChild(panel);
  const types=[...new Set(lights.map(x=>x.type))];const typeBox=panel.querySelector('.dm-pbr-types');
  types.forEach(t=>{const b=document.createElement('button');b.textContent=({spot:'Споты',light_point:'Светильники',chandelier:'Люстры',strip:'Линии',track:'Треки',cornice:'Карниз'})[t]||t;b.dataset.type=t;b.classList.add('active');typeBox.appendChild(b);b.onclick=()=>{b.classList.toggle('active');const on=b.classList.contains('active');lights.filter(x=>x.type===t).forEach(x=>{x.light.intensity=on?x.base:0;if(x.mesh?.material?.emissive)x.mesh.material.emissive.setHex(on?0xffe7bf:0x111111);});};});
  panel.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>{panel.querySelectorAll('[data-mode]').forEach(x=>x.classList.toggle('active',x===b));const night=b.dataset.mode==='night';scene.background=new THREE.Color(night?0x101720:0xcbd7e2);if(scene.userData.dmDayEnv)scene.environment=night?(scene.userData.dmNightEnv||scene.userData.dmDayEnv):scene.userData.dmDayEnv;scene.traverse(o=>{if(o.isDirectionalLight&&o.userData.isSun){o.intensity=night?0.18:3.2;o.color.setHex(night?0x9bb6e8:0xfff0d8);}if(o.userData.isHemi)o.intensity=night?.22:1.45;if(o.userData.isAmbient)o.intensity=night?.18:.28;});renderer.toneMappingExposure=night?1.05:1.22;});
  panel.querySelector('[data-lights="all"]').onclick=()=>{panel.querySelectorAll('[data-lights]').forEach(x=>x.classList.toggle('active',x.dataset.lights==='all'));lights.forEach(x=>x.light.intensity=x.base);typeBox.querySelectorAll('button').forEach(x=>x.classList.add('active'));};
  panel.querySelector('[data-lights="off"]').onclick=()=>{panel.querySelectorAll('[data-lights]').forEach(x=>x.classList.toggle('active',x.dataset.lights==='off'));lights.forEach(x=>x.light.intensity=0);typeBox.querySelectorAll('button').forEach(x=>x.classList.remove('active'));};
  let ceilingVisible=true,sideView=false;
  panel.querySelector('[data-ceiling]').onclick=e=>{ceilingVisible=!ceilingVisible;roomGroup.traverse(o=>{if(o.name==='Ceiling')o.visible=ceilingVisible;});e.currentTarget.textContent='Потолок: '+(ceilingVisible?'вкл.':'выкл.');};
  panel.querySelector('[data-side]').onclick=e=>{sideView=!sideView;roomGroup.traverse(o=>{if(o.userData?.isWall&&o.material){const ms=Array.isArray(o.material)?o.material:[o.material];ms.forEach(m=>{m.transparent=sideView;m.opacity=sideView ? 0.18 : 1;m.depthWrite=!sideView;m.needsUpdate=true;});}});e.currentTarget.classList.toggle('active',sideView);};
  panel.querySelectorAll('[data-color]').forEach(inp=>inp.addEventListener('input',()=>{const c=inp.value;if(inp.dataset.color==='wall'){mats.wall.color.set(c);roomGroup.traverse(o=>{if(o.userData?.isWall){const ms=Array.isArray(o.material)?o.material:[o.material];ms.forEach(m=>m.color.set(c));}});}else{mats.floor.color.set(c);}}));
  if(data.preferredWallColor)panel.querySelector('[data-color=wall]').value=data.preferredWallColor;
  if(data.preferredFloorColor)panel.querySelector('[data-color=floor]').value=data.preferredFloorColor;
  panel.querySelector('.dm-pbr-quality b').textContent=window.innerWidth<700?'Mobile / balanced':'Desktop / high';
  return panel;
}
function setupWalkControls(host,camera,renderer,polygons,bounds) {
  const overlay=document.createElement('div');overlay.className='dm-pbr-look';host.appendChild(overlay);
  const joy=document.createElement('div');joy.className='dm-pbr-joystick';joy.innerHTML='<div class="dm-pbr-stick"></div>';host.appendChild(joy);
  const hint=document.createElement('div');hint.className='dm-pbr-hint';hint.textContent='Джойстик: движение · Проведите справа: обзор';host.appendChild(hint);
  let yaw=0,pitch=-.05,moveX=0,moveY=0,drag=false,lastX=0,lastY=0,joyPid=null;
  const start=new THREE.Vector3((bounds.minX+bounds.maxX)/2,1.58,(bounds.minZ+bounds.maxZ)/2);
  const first=polygons.find(p=>pointInPolygon({x:start.x,z:start.z},p))||polygons[0];
  if(first&&!pointInPolygon({x:start.x,z:start.z},first)){
    let a=0,cx=0,cz=0;for(let i=0;i<first.length;i++){const p=first[i],q=first[(i+1)%first.length],cross=p.x*q.z-q.x*p.z;a+=cross;cx+=(p.x+q.x)*cross;cz+=(p.z+q.z)*cross;}
    let c=Math.abs(a)>1e-8?{x:cx/(3*a),z:cz/(3*a)}:first[0];
    if(!pointInPolygon(c,first)){c={x:first[0].x*.65+first[1].x*.2+first[2].x*.15,z:first[0].z*.65+first[1].z*.2+first[2].z*.15};}
    start.set(c.x,1.58,c.z);
  }
  camera.position.copy(start);
  function orient(){camera.rotation.order='YXZ';camera.rotation.y=yaw;camera.rotation.x=pitch;}
  orient();
  overlay.addEventListener('pointerdown',e=>{drag=true;lastX=e.clientX;lastY=e.clientY;overlay.setPointerCapture(e.pointerId);});
  overlay.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-lastX,dy=e.clientY-lastY;lastX=e.clientX;lastY=e.clientY;yaw-=dx*.004;pitch=Math.max(-1.05,Math.min(1.05,pitch-dy*.0035));orient();});
  overlay.addEventListener('pointerup',()=>drag=false);overlay.addEventListener('pointercancel',()=>drag=false);
  const stick=joy.querySelector('.dm-pbr-stick');
  joy.addEventListener('pointerdown',e=>{joyPid=e.pointerId;joy.setPointerCapture(e.pointerId);updateJoy(e);});
  joy.addEventListener('pointermove',e=>{if(e.pointerId===joyPid)updateJoy(e);});
  function updateJoy(e){const r=joy.getBoundingClientRect(),cx=r.left+r.width/2,cy=r.top+r.height/2,dx=e.clientX-cx,dy=e.clientY-cy,lim=r.width*.31,len=Math.hypot(dx,dy)||1;moveX=dx/Math.max(lim,len);moveY=dy/Math.max(lim,len);stick.style.transform=`translate(${moveX*lim}px,${moveY*lim}px)`;}
  function releaseJoy(){joyPid=null;moveX=moveY=0;stick.style.transform='translate(0,0)';}
  joy.addEventListener('pointerup',releaseJoy);joy.addEventListener('pointercancel',releaseJoy);
  const keys={};const keydown=e=>{keys[e.key.toLowerCase()]=true;};const keyup=e=>{keys[e.key.toLowerCase()]=false;};window.addEventListener('keydown',keydown);window.addEventListener('keyup',keyup);
  const onWheel=e=>{e.preventDefault();camera.fov=Math.max(48,Math.min(82,camera.fov+(e.deltaY>0?2.5:-2.5)));camera.updateProjectionMatrix();};overlay.addEventListener('wheel',onWheel,{passive:false});
  function canStand(x,z){for(const poly of polygons){if(!pointInPolygon({x,z},poly))continue;let min=Infinity;for(let i=0;i<poly.length;i++){const a=poly[i],b=poly[(i+1)%poly.length],dx=b.x-a.x,dz=b.z-a.z,t=Math.max(0,Math.min(1,((x-a.x)*dx+(z-a.z)*dz)/(dx*dx+dz*dz||1))),px=a.x+t*dx,pz=a.z+t*dz;min=Math.min(min,Math.hypot(x-px,z-pz));}if(min>.13)return true;}return false;}
  let last=performance.now();let raf=0;
  function loop(now){raf=requestAnimationFrame(loop);const dt=Math.min(.05,(now-last)/1000);last=now;const f=(keys.w||keys.arrowup?1:0)-(keys.s||keys.arrowdown?1:0)-moveY;const r=(keys.d||keys.arrowright?1:0)-(keys.a||keys.arrowleft?1:0)+moveX;const speed=(keys.shift?3.1:2.0)*dt;const dx=(-Math.sin(yaw)*f+Math.cos(yaw)*r)*speed,dz=(-Math.cos(yaw)*f-Math.sin(yaw)*r)*speed;const nx=camera.position.x+dx,nz=camera.position.z+dz;if(canStand(nx,nz)){camera.position.x=nx;camera.position.z=nz;}camera.position.y=1.58;}
  raf=requestAnimationFrame(loop);
  return ()=>{cancelAnimationFrame(raf);window.removeEventListener('keydown',keydown);window.removeEventListener('keyup',keyup);overlay.removeEventListener('wheel',onWheel);};
}

export async function renderDobryPBRScene(data) {
  if(state?.dispose)state.dispose();
  const host=document.getElementById('client-preview-3d');if(!host)throw new Error('Контейнер 3D не найден');
  host.innerHTML='';host.style.display='block';host.style.position='relative';host.style.width='100%';host.style.height='100%';host.style.minHeight='280px';host.style.overflow='hidden';host.style.background='#cbd7e2';
  const isMobile=/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent||'')||window.innerWidth<700;
  const W=Math.max(320,host.clientWidth||window.innerWidth),H=Math.max(280,host.clientHeight||window.innerHeight-100);
  const rawRooms=(data.isApartmentPlan&&Array.isArray(data.aptRooms)&&data.aptRooms.length?data.aptRooms.map(r=>r.points):[data.points]).filter(p=>Array.isArray(p)&&p.length>=3);
  if(!rawRooms.length)throw new Error('Сначала постройте замкнутый контур помещения');
  const all=rawRooms.flat();const minX=Math.min(...all.map(p=>p.x)),maxX=Math.max(...all.map(p=>p.x)),minY=Math.min(...all.map(p=>p.y)),maxY=Math.max(...all.map(p=>p.y));
  const cx=(minX+maxX)/2,cy=(minY+maxY)/2;const fit=Math.min(1,Math.max(.35,8/Math.max((maxX-minX)/100,(maxY-minY)/100,1)));
  const conv=poly=>poly.map(p=>({x:(p.x-cx)/100*fit,z:(p.y-cy)/100*fit}));const polygons=rawRooms.map(conv);
  const bounds={minX:Math.min(...polygons.flat().map(p=>p.x)),maxX:Math.max(...polygons.flat().map(p=>p.x)),minZ:Math.min(...polygons.flat().map(p=>p.z)),maxZ:Math.max(...polygons.flat().map(p=>p.z))};
  const height=Math.max(2.2,Math.min(4,Number(data.roomHeightM)||2.7));
  const renderer=new THREE.WebGLRenderer({antialias:!isMobile,preserveDrawingBuffer:true,powerPreference:isMobile?'default':'high-performance',alpha:false,stencil:false});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,isMobile?1.15:1.65));renderer.setSize(W,H);renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFSoftShadowMap;renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1.22;renderer.setClearColor(0xcbd7e2,1);
  renderer.domElement.style.cssText='position:absolute;inset:0;width:100%;height:100%;display:block;z-index:1;touch-action:none;';host.appendChild(renderer.domElement);
  const scene=new THREE.Scene();scene.background=new THREE.Color(0xcbd7e2);scene.fog=new THREE.Fog(0xcbd7e2,14,34);
  const camera=new THREE.PerspectiveCamera(68,W/H,.05,80);
  const mats=makeMaterials(renderer.capabilities.getMaxAnisotropy());await loadReferencePBRTextures(mats,renderer.capabilities.getMaxAnisotropy());if(data.preferredWallColor)mats.wall.color.set(data.preferredWallColor);if(data.preferredFloorColor)mats.floor.color.set(data.preferredFloorColor);
  const ceilingColorMap={'белый':'#f5f4f0','черный':'#252525','чёрный':'#252525','бежевый':'#d7c7ae','серый':'#a9a9a9','коричневый':'#6d4b35','красный':'#8f2929','синий':'#304c78','зеленый':'#425b48','зелёный':'#425b48'};const ceilingHex=ceilingColorMap[String(data.selectedColor||'Белый').toLowerCase()]||'#f5f4f0';mats.ceiling.color.set(ceilingHex);const ceilingFinish=String(data.selectedMaterial||'Мат').toLowerCase();mats.ceiling.roughness=ceilingFinish.includes('глян')?.10:(ceilingFinish.includes('сат')?.38:.82);mats.ceiling.clearcoat=ceilingFinish.includes('глян')?.8:.12;
  const roomGroup=new THREE.Group();scene.add(roomGroup);
  const windowEdges=new Set();(data.fixtures||[]).forEach(f=>{if(f?.type==='cornice'&&Number.isInteger(f.edge_index))windowEdges.add(f.edge_index);});
  polygons.forEach((poly,ri)=>{let doorEdge=0;let best=-1;for(let i=0;i<poly.length;i++){const e=edgeInfo(poly,i);if(!windowEdges.has(i)&&e.len>best){best=e.len;doorEdge=i;}}buildRoom(roomGroup,mats,poly,height,windowEdges,doorEdge);});
  // Internal partitions from the apartment plan
  (data.aptInternalWalls||[]).forEach(w=>{if(!w?.a||!w?.b)return;const a={x:(w.a.x-cx)/100*fit,z:(w.a.y-cy)/100*fit},b={x:(w.b.x-cx)/100*fit,z:(w.b.y-cy)/100*fit};const len=Math.hypot(b.x-a.x,b.z-a.z);if(len<.08)return;const m=new THREE.Mesh(new THREE.BoxGeometry(len,height,.11),mats.wall.clone());m.position.set((a.x+b.x)/2,height/2,(a.z+b.z)/2);m.rotation.y=-Math.atan2(b.z-a.z,b.x-a.x);m.castShadow=true;m.receiveShadow=true;roomGroup.add(m);});
  const firstRoom=polygons[0];const furnitureBounds={minX:Math.min(...firstRoom.map(p=>p.x)),maxX:Math.max(...firstRoom.map(p=>p.x)),minZ:Math.min(...firstRoom.map(p=>p.z)),maxZ:Math.max(...firstRoom.map(p=>p.z))};
  addFurniture(roomGroup,mats,furnitureBounds);
  await loadReferenceFurniture(roomGroup,furnitureBounds,fit);
  // Curtains on the same edges that carry cornices in the user's plan
  polygons.forEach(poly=>{for(let i=0;i<poly.length;i++){if(windowEdges.has(i))addCurtains(roomGroup,mats,edgeInfo(poly,i),height,data.preferredCurtainColor);}});
  // Visible perimeter ceiling profile, with a dark reveal for shadow-gap systems.
  polygons.forEach((poly,ri)=>{for(let i=0;i<poly.length;i++){const e=edgeInfo(poly,i);const prof=String((data.sideProfiles||[])[i]||'').toLowerCase();const shadow=prof.includes('тен');const mat=shadow?mats.black:mats.metal;const y=height-.018;const line=new THREE.Mesh(new THREE.BoxGeometry(e.len,.018,.022),mat);line.position.set((e.a.x+e.b.x)/2,y,(e.a.z+e.b.z)/2);line.rotation.y=-e.angle;line.castShadow=true;roomGroup.add(line);}});
  const lightObjects=[];const origin={cx,cy,polygons};(data.fixtures||[]).forEach(f=>makeLightFixture(roomGroup,mats,f,origin,fit,height,lightObjects));
  const hemi=new THREE.HemisphereLight(0xe7f1ff,0x8e7760,isMobile?1.25:1.45);hemi.userData.isHemi=true;scene.add(hemi);
  const ambient=new THREE.AmbientLight(0xffffff,.28);ambient.userData.isAmbient=true;scene.add(ambient);
  const sun=new THREE.DirectionalLight(0xffedcf,isMobile?2.4:3.2);sun.position.set(bounds.minX-3,height+5,bounds.minZ-4);sun.castShadow=true;sun.userData.isSun=true;sun.shadow.mapSize.set(isMobile?1024:2048,isMobile?1024:2048);sun.shadow.camera.left=-8;sun.shadow.camera.right=8;sun.shadow.camera.top=8;sun.shadow.camera.bottom=-8;sun.shadow.bias=-.00018;sun.shadow.normalBias=.025;sun.shadow.radius=isMobile?3:5;scene.add(sun);scene.add(sun.target);
  // HDR environment from the reference PBR project; use a generated studio environment if the network is unavailable.
  let pmrem=null,envTexture=null,nightEnvTexture=null;
  try{pmrem=new THREE.PMREMGenerator(renderer);pmrem.compileEquirectangularShader();const hdr=await withTimeout(new RGBELoader().setDataType(THREE.HalfFloatType).loadAsync(CDN_HDR),6000,'Day HDRI loading');envTexture=pmrem.fromEquirectangular(hdr).texture;scene.environment=envTexture;hdr.dispose();
    try{const nightHdr=await withTimeout(new RGBELoader().setDataType(THREE.HalfFloatType).loadAsync('https://nurygus.github.io/pbr_demo_3d/textures/hdri/moonless_golf_256.hdr'),5000,'Night HDRI loading');nightEnvTexture=pmrem.fromEquirectangular(nightHdr).texture;nightHdr.dispose();}catch(nightErr){console.warn('Night HDRI unavailable; reusing day environment.',nightErr);}
  }catch(err){try{const env=new RoomEnvironment();envTexture=pmrem?.fromScene(env,.04)?.texture||null;if(envTexture)scene.environment=envTexture;env.dispose();}catch(e){console.warn('PBR environment fallback',e);}}
  scene.userData.dmDayEnv=envTexture;scene.userData.dmNightEnv=nightEnvTexture;
  // Post-processing: SSAO for contact depth + restrained bloom. Disabled on low-power mobile.
  let composer=null,n8aoPass=null;
  if(!isMobile){try{composer=new EffectComposer(renderer);composer.addPass(new RenderPass(scene,camera));try{const n8=await import('n8ao');n8aoPass=new n8.N8AOPass(scene,camera,W,H);if(n8aoPass.configuration){n8aoPass.configuration.aoSamples=16;n8aoPass.configuration.denoiseSamples=8;n8aoPass.configuration.denoiseRadius=12;n8aoPass.configuration.aoRadius=.42;n8aoPass.configuration.intensity=2.2;}composer.addPass(n8aoPass);}catch(n8err){console.warn('N8AO unavailable, using built-in SSAO',n8err);const ao=new SSAOPass(scene,camera,W,H);ao.kernelRadius=14;ao.minDistance=.002;ao.maxDistance=.16;composer.addPass(ao);}const bloom=new UnrealBloomPass(new THREE.Vector2(W,H),.10,.32,.9);composer.addPass(bloom);composer.addPass(new OutputPass());}catch(e){console.warn('Postprocessing fallback',e);composer=null;}}
  // Give all room geometry proper shadow receiving/casting behavior.
  roomGroup.traverse(o=>{if(o.isMesh){if(o.name==='PBR Floor'||o.userData.isWall||o.name==='Ceiling')o.receiveShadow=true;if(o.name!=='PBR Floor')o.castShadow=o.castShadow!==false;}});
  const controlsCleanup=setupWalkControls(host,camera,renderer,polygons,bounds);addLightingControls(host,lightObjects,renderer,scene,roomGroup,mats,data);
  let resizeTimer=0;const onResize=()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{const w=Math.max(320,host.clientWidth||window.innerWidth),h=Math.max(280,host.clientHeight||window.innerHeight-100);camera.aspect=w/h;camera.updateProjectionMatrix();renderer.setSize(w,h);composer?.setSize(w,h);},80);};window.addEventListener('resize',onResize);
  let raf=0;const render=()=>{raf=requestAnimationFrame(render);if(composer)composer.render();else renderer.render(scene,camera);};render();
  const dispose=()=>{cancelAnimationFrame(raf);controlsCleanup();window.removeEventListener('resize',onResize);composer?.dispose?.();scene.traverse(o=>{if(o.geometry)o.geometry.dispose();const mm=Array.isArray(o.material)?o.material:[o.material];mm.filter(Boolean).forEach(m=>{['map','normalMap','bumpMap','roughnessMap','metalnessMap','emissiveMap'].forEach(k=>m[k]?.dispose?.());m.dispose?.();});});envTexture?.dispose?.();nightEnvTexture?.dispose?.();pmrem?.dispose?.();renderer.dispose();if(renderer.domElement.parentNode)renderer.domElement.parentNode.removeChild(renderer.domElement);host.querySelectorAll('.dm-pbr-controls,.dm-pbr-joystick,.dm-pbr-look,.dm-pbr-hint,style').forEach(x=>x.remove());};
  state={renderer,scene,camera,dispose};window.__dobryPbrCapture=()=>{if(composer)composer.render();else renderer.render(scene,camera);return renderer.domElement.toDataURL('image/png');};
  window.stopDobryPhotoRender=()=>{const m=document.getElementById('dm-pbr-photo-modal');if(m)m.remove();};
  window.startDobryPhotoRender=()=>{
    if(!window.__dobryPbrCapture)return;
    try{
      const oldDpr=renderer.getPixelRatio(),w=Math.max(320,host.clientWidth||W),h=Math.max(280,host.clientHeight||H),hiDpr=Math.min(2,Math.max(oldDpr,1.5));
      cancelAnimationFrame(raf);renderer.setPixelRatio(hiDpr);renderer.setSize(w,h);composer?.setSize(w,h);if(composer)composer.render();else renderer.render(scene,camera);
      const url=renderer.domElement.toDataURL('image/png');renderer.setPixelRatio(oldDpr);renderer.setSize(w,h);composer?.setSize(w,h);raf=requestAnimationFrame(render);
      window.stopDobryPhotoRender();const modal=document.createElement('div');modal.id='dm-pbr-photo-modal';modal.style.cssText='position:absolute;inset:0;z-index:50;background:rgba(7,9,12,.96);display:flex;flex-direction:column;align-items:center;justify-content:center;padding:14px;gap:12px;color:#fff;font:13px system-ui';
      const title=document.createElement('div');title.textContent='Фоторендер HD · PBR';title.style.fontWeight='700';const img=document.createElement('img');img.src=url;img.style.cssText='max-width:100%;max-height:calc(100% - 70px);object-fit:contain;border-radius:8px';
      const actions=document.createElement('div');actions.style.cssText='display:flex;gap:8px';const save=document.createElement('a');save.href=url;save.download='dobry-master-pbr-hd.png';save.textContent='Сохранить фото';save.style.cssText='padding:10px 16px;background:#d2b58a;color:#171717;border-radius:8px;text-decoration:none;font-weight:700';const close=document.createElement('button');close.textContent='Вернуться в сцену';close.style.cssText='padding:10px 16px;border:1px solid #ffffff55;background:#ffffff12;color:#fff;border-radius:8px';close.onclick=()=>modal.remove();actions.append(save,close);modal.append(title,img,actions);host.appendChild(modal);
    }catch(e){console.error('PBR photo render failed',e);alert('Не удалось создать HD-фото: '+(e.message||e));}
  };
  window.__dobryPbrDispose=()=>{dispose();state=null;window.__dobryPbrCapture=null;window.__dobryPbrDispose=null;window.stopDobryPhotoRender?.();};
  return state;
}

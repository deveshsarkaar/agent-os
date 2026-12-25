let THREE;
try {
  THREE = await import("https://unpkg.com/three@0.160.0/build/three.module.js");
} catch (err) {
  try {
    THREE = await import("https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js");
  } catch (err2) {
    THREE = await import("./vendor/three.module.js");
  }
}

const ACCENTS = ["#2f6bff", "#7a4df5", "#f26a2e", "#12a594", "#c9971f", "#d6336c", "#3a8ee6", "#8b5cf6"];
const SKIN = ["#f0c9a4", "#e3b08a", "#cf9a6b", "#f6d7bb", "#b87c50", "#d9a877"];
const HAIR = ["#221d18", "#3a2a1d", "#141414", "#4a3324", "#2f2016"];
const SHIRTS = ["#1f3b6e", "#22405f", "#2b3550", "#1d3557", "#23405c"];

const MAT = {};
function mat(name, opts) {
  if (!MAT[name]) MAT[name] = new THREE.MeshStandardMaterial(opts);
  return MAT[name];
}
function white() { return mat("white", { color: "#ffffff", roughness: 0.55 }); }
function offwhite() { return mat("offwhite", { color: "#f6f4f8", roughness: 0.7 }); }
function metalDark() { return mat("metalDark", { color: "#2b2f36", roughness: 0.45, metalness: 0.4 }); }
function trouser() { return mat("trouser", { color: "#20293a", roughness: 0.85 }); }
function skinMat(i) { return new THREE.MeshStandardMaterial({ color: SKIN[i % SKIN.length], roughness: 0.8 }); }

function canvasTex(w, h, draw, repeat) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const g = c.getContext("2d");
  draw(g, w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  if (repeat) { t.wrapS = THREE.RepeatWrapping; t.wrapT = THREE.RepeatWrapping; t.repeat.set(repeat[0], repeat[1]); }
  return t;
}

function marbleTexture() {
  return canvasTex(512, 512, function (g, w, h) {
    g.fillStyle = "#f5f3f7"; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 30; i++) {
      g.beginPath();
      let x = Math.random() * w, y = Math.random() * h;
      g.moveTo(x, y);
      for (let k = 0; k < 5; k++) {
        x += (Math.random() - 0.5) * 190;
        y += (Math.random() - 0.5) * 190;
        g.lineTo(x, y);
      }
      g.strokeStyle = "rgba(186,188,203," + (0.10 + Math.random() * 0.18) + ")";
      g.lineWidth = 0.5 + Math.random() * 2;
      g.stroke();
    }
    g.strokeStyle = "rgba(158,158,172,0.30)"; g.lineWidth = 2;
    g.strokeRect(1, 1, w - 2, h - 2);
  }, [7, 5]);
}

function skylineTexture() {
  return canvasTex(2048, 640, function (g, w, h) {
    const sky = g.createLinearGradient(0, 0, 0, h);
    sky.addColorStop(0, "#bcdcff");
    sky.addColorStop(0.5, "#e6f2ff");
    sky.addColorStop(1, "#ffffff");
    g.fillStyle = sky; g.fillRect(0, 0, w, h);
    for (let layer = 0; layer < 3; layer++) {
      const base = h * (0.74 + layer * 0.07);
      const alpha = 0.16 + layer * 0.13;
      let x = -40;
      while (x < w + 40) {
        const bw = 24 + Math.random() * 76;
        const bh = 50 + Math.random() * (h * 0.46);
        g.fillStyle = "rgba(110,142,186," + alpha + ")";
        g.fillRect(x, base - bh, bw, bh);
        g.fillStyle = "rgba(255,255,255," + (alpha * 0.55) + ")";
        for (let wy = base - bh + 9; wy < base - 8; wy += 15) {
          for (let wx = x + 5; wx < x + bw - 6; wx += 13) {
            if (Math.random() > 0.5) g.fillRect(wx, wy, 6, 8);
          }
        }
        x += bw + 6 + Math.random() * 16;
      }
    }
  });
}

function badgeTexture(text, color) {
  const c = document.createElement("canvas");
  c.width = 512; c.height = 128;
  const g = c.getContext("2d");
  g.clearRect(0, 0, 512, 128);
  g.fillStyle = "rgba(255,255,255,0.97)";
  if (g.roundRect) { g.beginPath(); g.roundRect(4, 24, 504, 80, 40); g.fill(); }
  else g.fillRect(4, 24, 504, 80);
  g.fillStyle = color;
  g.beginPath(); g.arc(62, 64, 26, 0, Math.PI * 2); g.fill();
  g.fillStyle = "#ffffff";
  g.font = "700 30px system-ui, sans-serif";
  g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(String(text).trim().charAt(0).toUpperCase(), 62, 66);
  g.fillStyle = "#1b2436";
  g.font = "600 46px system-ui, sans-serif";
  g.textAlign = "left";
  g.fillText(text, 104, 66);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function logoTexture(name, sub) {
  return canvasTex(1024, 512, function (g, w, h) {
    g.clearRect(0, 0, w, h);
    const grd = g.createLinearGradient(0, 0, w, h);
    grd.addColorStop(0, "#ffffff"); grd.addColorStop(1, "#eef1ff");
    g.fillStyle = grd; g.fillRect(0, 0, w, h);
    g.fillStyle = "#2f6bff";
    g.beginPath(); g.arc(250, 200, 96, 0, Math.PI * 2); g.fill();
    g.fillStyle = "#ffffff";
    g.font = "800 118px system-ui, sans-serif";
    g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText("G", 250, 205);
    g.fillStyle = "#16233d";
    g.font = "800 88px system-ui, sans-serif";
    g.textAlign = "left";
    g.fillText(name, 372, 190);
    g.fillStyle = "#2f6bff";
    g.font = "600 38px system-ui, sans-serif";
    g.fillText(sub, 372, 262);
  });
}

function glassPanel(w, h) {
  const g = new THREE.Group();
  const pane = new THREE.Mesh(
    new THREE.PlaneGeometry(w, h),
    new THREE.MeshPhysicalMaterial({
      color: "#cfe3f7", transparent: true, opacity: 0.22,
      roughness: 0.08, metalness: 0.0, side: THREE.DoubleSide, depthWrite: false,
    })
  );
  pane.position.y = h / 2;
  const rail = new THREE.Mesh(new THREE.BoxGeometry(w, 0.06, 0.06), white());
  rail.position.y = h;
  g.add(pane, rail);
  return g;
}

function makeDesk(width) {
  const w = width || 2.2;
  const g = new THREE.Group();
  const top = new THREE.Mesh(new THREE.BoxGeometry(w, 0.07, 0.9), white());
  top.position.y = 0.74;
  const mod = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.56, 0.82), offwhite());
  mod.position.set(w / 2 - 0.3, 0.4, 0);
  const drawer = new THREE.Mesh(new THREE.BoxGeometry(0.4, 0.02, 0.02), metalDark());
  drawer.position.set(w / 2 - 0.3, 0.58, 0.42);
  g.add(top, mod, drawer);
  g.traverse(function (o) { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  return g;
}

function makeMonitor(scale) {
  const s = scale || 1;
  const g = new THREE.Group();
  const stand = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.02, 0.14), metalDark());
  stand.position.y = 0.01;
  const arm = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.16, 0.05), metalDark());
  arm.position.y = 0.09;
  const frame = new THREE.Mesh(new THREE.BoxGeometry(0.66 * s, 0.42 * s, 0.03), metalDark());
  frame.position.y = 0.36 * s;
  const screen = new THREE.Mesh(
    new THREE.PlaneGeometry(0.62 * s, 0.38 * s),
    new THREE.MeshBasicMaterial({ color: "#dfe9ff" })
  );
  screen.position.set(0, 0.36 * s, 0.018);
  g.add(stand, arm, frame, screen);
  return g;
}

function makeChair() {
  const g = new THREE.Group();
  const seat = new THREE.Mesh(new THREE.BoxGeometry(0.52, 0.08, 0.52), mat("seat", { color: "#2b3550", roughness: 0.75 }));
  seat.position.y = 0.46;
  const back = new THREE.Mesh(new THREE.BoxGeometry(0.52, 0.6, 0.07), mat("seat", { color: "#2b3550", roughness: 0.75 }));
  back.position.set(0, 0.76, -0.23);
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 0.4, 8), metalDark());
  post.position.y = 0.24;
  g.add(seat, back, post);
  for (let i = 0; i < 5; i++) {
    const a = (i / 5) * Math.PI * 2;
    const leg = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.04, 0.05), metalDark());
    leg.position.set(Math.cos(a) * 0.16, 0.04, Math.sin(a) * 0.16);
    leg.rotation.y = -a;
    g.add(leg);
  }
  g.traverse(function (o) { if (o.isMesh) o.castShadow = true; });
  return g;
}

function makePlant(scale) {
  const s = scale || 1;
  const g = new THREE.Group();
  const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.19 * s, 0.15 * s, 0.34 * s, 14), white());
  pot.position.y = 0.17 * s;
  const soil = new THREE.Mesh(new THREE.CylinderGeometry(0.17 * s, 0.17 * s, 0.03 * s, 12), mat("soil", { color: "#4a3a2a", roughness: 1 }));
  soil.position.y = 0.33 * s;
  const leafMat = mat("leaf", { color: "#3f9d6b", roughness: 0.85 });
  const leafMat2 = mat("leaf2", { color: "#57b57d", roughness: 0.85 });
  for (let i = 0; i < 9; i++) {
    const a = (i / 9) * Math.PI * 2;
    const h = (0.42 + Math.random() * 0.4) * s;
    const leaf = new THREE.Mesh(new THREE.SphereGeometry(0.11 * s, 8, 6), i % 2 ? leafMat2 : leafMat);
    leaf.position.set(Math.cos(a) * 0.16 * s, 0.36 * s + h * 0.55, Math.sin(a) * 0.16 * s);
    leaf.scale.set(1.5, 1.1, 1.5);
    leaf.rotation.z = Math.cos(a) * 0.5;
    leaf.rotation.x = Math.sin(a) * 0.5;
    g.add(leaf);
  }
  g.add(pot, soil);
  g.traverse(function (o) { if (o.isMesh) o.castShadow = true; });
  return g;
}

function makePerson(index, seated) {
  const g = new THREE.Group();
  const skin = skinMat(index);
  const shirt = new THREE.MeshStandardMaterial({ color: SHIRTS[index % SHIRTS.length], roughness: 0.7 });
  const hairM = new THREE.MeshStandardMaterial({ color: HAIR[index % HAIR.length], roughness: 0.9 });

  const hipY = seated ? 0.5 : 0.78;
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.19, seated ? 0.44 : 0.5, 6, 12), shirt);
  torso.position.y = hipY + (seated ? 0.3 : 0.36);

  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.07, 0.08, 8), skin);
  neck.position.y = torso.position.y + (seated ? 0.32 : 0.36);

  const head = new THREE.Mesh(new THREE.SphereGeometry(0.155, 20, 16), skin);
  head.position.y = neck.position.y + 0.16;

  const hair = new THREE.Mesh(new THREE.SphereGeometry(0.162, 20, 12, 0, Math.PI * 2, 0, Math.PI * 0.62), hairM);
  hair.position.copy(head.position);
  hair.position.y += 0.015;

  const armGeo = new THREE.CapsuleGeometry(0.052, 0.26, 4, 8);
  const armL = new THREE.Mesh(armGeo, shirt);
  const armR = new THREE.Mesh(armGeo, shirt);
  const shoulderY = torso.position.y + 0.16;
  armL.position.set(-0.235, shoulderY - 0.16, 0);
  armR.position.set(0.235, shoulderY - 0.16, 0);
  armL.rotation.x = seated ? -0.9 : 0.1;
  armR.rotation.x = seated ? -0.9 : 0.1;

  const handL = new THREE.Mesh(new THREE.SphereGeometry(0.055, 8, 6), skin);
  const handR = new THREE.Mesh(new THREE.SphereGeometry(0.055, 8, 6), skin);

  g.add(torso, neck, head, hair, armL, armR, handL, handR);

  if (seated) {
    const thighGeo = new THREE.CapsuleGeometry(0.075, 0.3, 4, 8);
    const thighL = new THREE.Mesh(thighGeo, trouser());
    const thighR = new THREE.Mesh(thighGeo, trouser());
    thighL.position.set(-0.1, 0.44, 0.16);
    thighR.position.set(0.1, 0.44, 0.16);
    thighL.rotation.x = Math.PI / 2;
    thighR.rotation.x = Math.PI / 2;
    const shinGeo = new THREE.CapsuleGeometry(0.068, 0.34, 4, 8);
    const shinL = new THREE.Mesh(shinGeo, trouser());
    const shinR = new THREE.Mesh(shinGeo, trouser());
    shinL.position.set(-0.1, 0.22, 0.32);
    shinR.position.set(0.1, 0.22, 0.32);
    g.add(thighL, thighR, shinL, shinR);
    g.userData.sitParts = [thighL, thighR, shinL, shinR];
    const standGeo = new THREE.CapsuleGeometry(0.072, 0.42, 4, 8);
    const standL = new THREE.Mesh(standGeo, trouser());
    const standR = new THREE.Mesh(standGeo, trouser());
    standL.position.set(-0.1, 0.32, 0);
    standR.position.set(0.1, 0.32, 0);
    standL.visible = false;
    standR.visible = false;
    g.add(standL, standR);
    g.userData.legL = standL;
    g.userData.legR = standR;
  } else {
    const legGeo = new THREE.CapsuleGeometry(0.072, 0.42, 4, 8);
    const legL = new THREE.Mesh(legGeo, trouser());
    const legR = new THREE.Mesh(legGeo, trouser());
    legL.position.set(-0.1, 0.32, 0);
    legR.position.set(0.1, 0.32, 0);
    g.add(legL, legR);
    g.userData.legL = legL;
    g.userData.legR = legR;
  }

  g.traverse(function (o) { if (o.isMesh) { o.castShadow = true; o.receiveShadow = false; } });
  g.userData.head = head;
  g.userData.hair = hair;
  g.userData.armL = armL;
  g.userData.armR = armR;
  g.userData.handL = handL;
  g.userData.handR = handR;
  g.userData.torso = torso;
  return g;
}

function makeSofa() {
  const g = new THREE.Group();
  const fabric = mat("sofa", { color: "#cfd2d8", roughness: 0.95 });
  const base = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.42, 0.95), fabric);
  base.position.y = 0.24;
  const back = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.55, 0.22), fabric);
  back.position.set(0, 0.6, -0.36);
  const armL = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.5, 0.95), fabric);
  armL.position.set(-1.2, 0.45, 0);
  const armR = armL.clone();
  armR.position.x = 1.2;
  g.add(base, back, armL, armR);
  for (let i = 0; i < 3; i++) {
    const cushion = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.14, 0.8), mat("cushion", { color: "#dfe2e8", roughness: 0.95 }));
    cushion.position.set(-0.75 + i * 0.75, 0.48, 0.02);
    g.add(cushion);
  }
  g.traverse(function (o) { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  return g;
}

function makeCoffeeTable() {
  const g = new THREE.Group();
  const top = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.55, 0.06, 28), mat("tableTop", { color: "#e9e6ee", roughness: 0.4 }));
  top.position.y = 0.36;
  const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.3, 0.36, 20), offwhite());
  leg.position.y = 0.18;
  g.add(top, leg);
  g.traverse(function (o) { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  return g;
}

export function initOffice3D({ canvas, departments, agents, onAgentClick }) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#eef1f7");
  scene.fog = new THREE.Fog("#eef1f7", 46, 76);

  const camera = new THREE.PerspectiveCamera(34, 1, 0.5, 260);
  camera.position.set(18, 16, 22);
  camera.lookAt(0, 0.4, 0.6);

  scene.add(new THREE.HemisphereLight("#ffffff", "#dfe3ee", 1.05));
  const sun = new THREE.DirectionalLight("#fff6e8", 1.7);
  sun.position.set(-9, 16, 9);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.camera.left = -18; sun.shadow.camera.right = 18;
  sun.shadow.camera.top = 18; sun.shadow.camera.bottom = -18;
  sun.shadow.camera.far = 60;
  scene.add(sun);
  const rim = new THREE.DirectionalLight("#cfe0ff", 0.55);
  rim.position.set(12, 9, -12);
  scene.add(rim);

  /* ---------- shell ---------- */
  const floorMat = new THREE.MeshStandardMaterial({ map: marbleTexture(), roughness: 0.25, metalness: 0.05 });
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(27, 20), floorMat);
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);

  const backWall = new THREE.Mesh(new THREE.PlaneGeometry(27, 1.1), offwhite());
  backWall.position.set(0, 0.55, -8.6);
  scene.add(backWall);

  const skylineTex = skylineTexture();
  const windowPane = new THREE.Mesh(
    new THREE.PlaneGeometry(24, 3.6),
    new THREE.MeshBasicMaterial({ map: skylineTex })
  );
  windowPane.position.set(0, 2.9, -8.58);
  scene.add(windowPane);

  for (let i = -5; i <= 5; i++) {
    const mullion = new THREE.Mesh(new THREE.BoxGeometry(0.09, 3.7, 0.1), white());
    mullion.position.set(i * 2.2, 2.9, -8.55);
    scene.add(mullion);
  }
  const sill = new THREE.Mesh(new THREE.BoxGeometry(24.2, 0.12, 0.24), white());
  sill.position.set(0, 1.06, -8.5);
  scene.add(sill);
  const head = new THREE.Mesh(new THREE.BoxGeometry(24.2, 0.16, 0.24), white());
  head.position.set(0, 4.72, -8.5);
  scene.add(head);

  const sideWallMat = mat("sideWall", { color: "#f3f2f7", roughness: 0.95 });
  const leftWall = new THREE.Mesh(new THREE.PlaneGeometry(20, 5.4), sideWallMat);
  leftWall.rotation.y = Math.PI / 2;
  leftWall.position.set(-13.2, 2.7, -0.5);
  scene.add(leftWall);
  const rightWall = new THREE.Mesh(new THREE.PlaneGeometry(20, 5.4), sideWallMat);
  rightWall.rotation.y = -Math.PI / 2;
  rightWall.position.set(13.2, 2.7, -0.5);
  scene.add(rightWall);

  const logo = new THREE.Mesh(new THREE.PlaneGeometry(4.6, 2.3), new THREE.MeshBasicMaterial({ map: logoTexture("GharLeads", "Smarter Real Estate. Bigger Deals.") }));
  logo.rotation.y = Math.PI / 2;
  logo.position.set(-13.15, 2.9, -4.6);
  scene.add(logo);

  const cove = new THREE.MeshBasicMaterial({ color: "#ffd9a8" });

  /* ---------- cabins ---------- */
  const depts = departments.slice(0, 6);
  const CW = 5.2, CD = 3.7;
  const slots = [
    { x: -8, z: -4.7 }, { x: 0, z: -5.1 }, { x: 8, z: -4.7 },
    { x: -8, z: 4.6 }, { x: 0, z: 4.9 }, { x: 8, z: 4.6 },
  ];

  const rooms = [];
  const charByAgent = new Map();
  const pickable = [];

  depts.forEach(function (dept, i) {
    const slot = slots[i % slots.length];
    const accent = ACCENTS[i % ACCENTS.length];
    const g = new THREE.Group();
    g.position.set(slot.x, 0, slot.z);
    scene.add(g);

    const rug = new THREE.Mesh(
      new THREE.BoxGeometry(CW, 0.06, CD),
      new THREE.MeshStandardMaterial({ color: new THREE.Color(accent).lerp(new THREE.Color("#e9eefc"), 0.82), roughness: 0.95 })
    );
    rug.position.y = 0.03;
    rug.receiveShadow = true;
    g.add(rug);

    // glass walls: back, left, right, and a front wall with a doorway gap
    const back = glassPanel(CW, 2.5);
    back.position.set(0, 0, -CD / 2);
    g.add(back);

    const left = glassPanel(CD, 2.5);
    left.rotation.y = Math.PI / 2;
    left.position.set(-CW / 2, 0, 0);
    g.add(left);

    const right = glassPanel(CD, 2.5);
    right.rotation.y = Math.PI / 2;
    right.position.set(CW / 2, 0, 0);
    g.add(right);

    const half = (CW - 1.5) / 2;
    const frontL = glassPanel(half, 2.5);
    frontL.position.set(-(CW / 2 - half / 2), 0, CD / 2);
    g.add(frontL);
    const frontR = glassPanel(half, 2.5);
    frontR.position.set(CW / 2 - half / 2, 0, CD / 2);
    g.add(frontR);

    [[-CW / 2, -CD / 2], [CW / 2, -CD / 2], [-CW / 2, CD / 2], [CW / 2, CD / 2]].forEach(function (p) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.09, 2.5, 0.09), white());
      post.position.set(p[0], 1.25, p[1]);
      g.add(post);
    });

    const strip = new THREE.Mesh(new THREE.BoxGeometry(CW + 0.1, 0.05, 0.06), cove);
    strip.position.set(0, 0.06, CD / 2 + 0.06);
    g.add(strip);
    const lamp = new THREE.PointLight("#ffe2bb", 0.6, 7, 2);
    lamp.position.set(0, 0.5, CD / 2 + 0.4);
    g.add(lamp);

    const desk = makeDesk(2.3);
    desk.position.set(0, 0, -CD / 2 + 1.0);
    g.add(desk);

    const mon1 = makeMonitor(1);
    mon1.position.set(-0.55, 0.78, -CD / 2 + 1.05);
    mon1.rotation.y = 0.12;
    g.add(mon1);
    const mon2 = makeMonitor(0.92);
    mon2.position.set(0.45, 0.78, -CD / 2 + 1.05);
    mon2.rotation.y = -0.1;
    g.add(mon2);

    const kb = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.02, 0.16), offwhite());
    kb.position.set(-0.5, 0.79, -CD / 2 + 1.28);
    g.add(kb);
    const mug = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.05, 0.11, 10), mat("mug", { color: "#ffffff", roughness: 0.5 }));
    mug.position.set(0.72, 0.83, -CD / 2 + 1.22);
    g.add(mug);

    const chair1 = makeChair();
    chair1.position.set(-0.62, 0, -CD / 2 + 1.75);
    chair1.rotation.y = Math.PI;
    g.add(chair1);
    const chair2 = makeChair();
    chair2.position.set(0.62, 0, -CD / 2 + 1.75);
    chair2.rotation.y = Math.PI;
    g.add(chair2);

    [desk, chair1, chair2, mon1, mon2, rug].forEach(function (o) {
      o.userData.roomDept = dept.id;
      pickable.push(o);
    });

    const plant = makePlant(1.05);
    plant.position.set(CW / 2 - 0.45, 0.02, CD / 2 - 0.55);
    g.add(plant);

    const badge = new THREE.Sprite(new THREE.SpriteMaterial({ map: badgeTexture(dept.name, accent), transparent: true, depthWrite: false }));
    badge.position.set(0, 3.15, CD / 2 - 0.4);
    badge.scale.set(2.3, 0.58, 1);
    g.add(badge);

    rooms.push({
      dept: dept,
      group: g,
      x: slot.x,
      z: slot.z,
      seats: [
        { x: slot.x - 0.62, z: slot.z - CD / 2 + 1.62 },
        { x: slot.x + 0.62, z: slot.z - CD / 2 + 1.62 },
      ],
      badge: badge,
    });
  });

  const loungeRug = new THREE.Mesh(new THREE.PlaneGeometry(6.6, 4.4), mat("loungeRug", { color: "#e6e9f3", roughness: 1 }));
  loungeRug.rotation.x = -Math.PI / 2;
  loungeRug.position.set(0, 0.012, 0.1);
  loungeRug.receiveShadow = true;
  scene.add(loungeRug);

  const sofa = makeSofa();
  sofa.position.set(0, 0, -1.6);
  scene.add(sofa);
  const table = makeCoffeeTable();
  table.position.set(0, 0, 0.5);
  scene.add(table);
  const loungePlantA = makePlant(1.5);
  loungePlantA.position.set(-3.6, 0, -1.5);
  scene.add(loungePlantA);
  const loungePlantB = makePlant(1.5);
  loungePlantB.position.set(3.6, 0, -1.5);
  scene.add(loungePlantB);

  const deptIndex = new Map(depts.map(function (d, i) { return [d.id, i]; }));
  const walkers = [];
  let visible = [];

  function slotFor(agent, seenCount) {
    const di = deptIndex.get(agent.department);
    if (di === undefined) return null;
    const room = rooms[di];
    if (!room) return null;
    if (seenCount < room.seats.length) return { room: room, seat: room.seats[seenCount], seated: true };
    return { room: room, seat: { x: room.x + (Math.random() - 0.5) * 2.2, z: room.z + 1.1 }, seated: false };
  }

  function sync(nextAgents, activity) {
    visible = (nextAgents || []).slice(0, 18);
    const seen = new Set();
    const perDept = {};
    visible.forEach(function (agent, i) {
      if (seen.has(agent.id)) return;
      seen.add(agent.id);
      const count = perDept[agent.department] || 0;
      perDept[agent.department] = count + 1;
      const slotInfo = slotFor(agent, count);
      if (!slotInfo) return;
      let entry = charByAgent.get(agent.id);
      if (!entry) {
        const mesh = makePerson(i, slotInfo.seated);
        mesh.position.set(slotInfo.seat.x, 0, slotInfo.seat.z);
        mesh.rotation.y = slotInfo.seated ? Math.PI : Math.PI;
        mesh.userData.agentId = agent.id;
        mesh.userData.seated = slotInfo.seated;
        mesh.userData.phase = Math.random() * 6.28;
        mesh.userData.home = new THREE.Vector3(slotInfo.seat.x, 0, slotInfo.seat.z);
        scene.add(mesh);
        entry = { mesh: mesh, agent: agent };
        charByAgent.set(agent.id, entry);
        pickable.push(mesh);
        if (!slotInfo.seated) walkers.push(agent.id);
      }
      entry.agent = agent;
      entry.mesh.userData.working = agent.status === "working";
      entry.mesh.userData.room = slotInfo.room;
      if (activity && activity[agent.department]) entry.mesh.userData.activity = activity[agent.department];
    });
    charByAgent.forEach(function (entry, id) {
      if (seen.has(id)) return;
      scene.remove(entry.mesh);
      charByAgent.delete(id);
      const i = pickable.indexOf(entry.mesh);
      if (i >= 0) pickable.splice(i, 1);
    });
    rooms.forEach(function (room) {
      const list = visible.filter(function (a) { return a.department === room.dept.id; });
      room.badge.material.opacity = 1;
      room.badge.scale.set(2.3, 0.58, 1);
      room.badge.userData.count = list.length;
    });
  }

  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  canvas.addEventListener("pointerdown", function (ev) {
    const rect = canvas.getBoundingClientRect();
    pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(pickable, true);
    if (!hits.length) return;
    if (!hits.length) {
      // forgiveness: a tap near a person still opens that person
      let best = null;
      let bestD = 72;
      const px = ev.clientX - rect.left;
      const py = ev.clientY - rect.top;
      charByAgent.forEach(function (entry) {
        const v = entry.mesh.position.clone();
        v.y += 0.95;
        v.project(camera);
        const sx = (v.x * 0.5 + 0.5) * rect.width;
        const sy = (-v.y * 0.5 + 0.5) * rect.height;
        const d = Math.sqrt((sx - px) * (sx - px) + (sy - py) * (sy - py));
        if (d < bestD) { bestD = d; best = entry.agent.id; }
      });
      if (best && onAgentClick) onAgentClick(best);
      return;
    }

    let obj = hits[0].object;
    let deptId = null;
    while (obj && !obj.userData.agentId) {
      if (!deptId && obj.userData.roomDept) deptId = obj.userData.roomDept;
      obj = obj.parent;
    }
    if (obj && obj.userData.agentId && onAgentClick) {
      onAgentClick(obj.userData.agentId);
      return;
    }
    if (deptId && onAgentClick) {
      let found = null;
      charByAgent.forEach(function (entry) {
        if (!found && entry.agent && entry.agent.department === deptId) found = entry.agent.id;
      });
      if (found) onAgentClick(found);
    }
  });

  const RISE = 0.28;
  function setStanding(mesh, standing) {
    const u = mesh.userData;
    if (u.standing === standing) return;
    u.standing = standing;
    const dy = standing ? RISE : -RISE;
    [u.torso, u.head, u.hair, u.armL, u.armR, u.handL, u.handR].forEach(function (o) {
      if (o) o.position.y += dy;
    });
    if (u.sitParts) u.sitParts.forEach(function (o) { o.visible = !standing; });
    if (u.legL) u.legL.visible = standing;
    if (u.legR) u.legR.visible = standing;
  }
  function faceTo(mesh, x, z) {
    const dx = x - mesh.position.x, dz = z - mesh.position.z;
    if (Math.abs(dx) + Math.abs(dz) > 0.0001) mesh.rotation.y = Math.atan2(dx, dz);
  }
  function walkTo(mesh, tx, tz, dt, speed, t) {
    const u = mesh.userData;
    const dx = tx - mesh.position.x, dz = tz - mesh.position.z;
    const d = Math.sqrt(dx * dx + dz * dz);
    if (d < 0.06) return true;
    const step = Math.min(dt * speed, d);
    mesh.position.x += (dx / d) * step;
    mesh.position.z += (dz / d) * step;
    keepOut2(mesh.position);
    faceTo(mesh, tx, tz);
    const ph = t * 7.2 + u.phase;
    mesh.position.y = Math.abs(Math.sin(ph)) * 0.03;
    if (u.legL) u.legL.rotation.x = Math.sin(ph) * 0.5;
    if (u.legR) u.legR.rotation.x = -Math.sin(ph) * 0.5;
    u.armL.rotation.x = Math.sin(ph) * 0.36;
    u.armR.rotation.x = -Math.sin(ph) * 0.36;
    u.armL.rotation.z = 0.08;
    u.armR.rotation.z = -0.08;
    return false;
  }

  const clock = new THREE.Clock();

  function resize() {
    const w = canvas.clientWidth || 900;
    const h = canvas.clientHeight || 540;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  window.addEventListener("resize", resize);
  resize();

  const walkTargets = [];
  for (let i = -3; i <= 3; i++) walkTargets.push(new THREE.Vector3(i * 2.2, 0, -2.1));
  for (let i = -3; i <= 3; i++) walkTargets.push(new THREE.Vector3(i * 2.2, 0, 2.1));


  // ---------- roaming staff: people walking the floor, chai round every cycle ----------
  function trayMesh() {
    const g = new THREE.Group();
    const tray = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.02, 0.24), metalDark());
    tray.position.set(0, 0.02, 0.26);
    g.add(tray);
    for (let i = 0; i < 3; i++) {
      const cup = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.026, 0.06, 10), white());
      cup.position.set(-0.1 + i * 0.1, 0.06, 0.26);
      g.add(cup);
    }
    return g;
  }

  const roaming = [];
  // walkable ring: the two aisles between the cabins, outside the lounge furniture
  const ROUTE = [[-4.1, -7.0], [-4.1, -2.6], [-4.1, 2.4], [-4.1, 7.0],
                 [4.1, 7.0], [4.1, 2.4], [4.1, -2.6], [4.1, -7.0]];
  // keep-out box around sofa, coffee table and the two lounge plants
  const KEEP_OUT = { x0: -4.3, x1: 4.3, z0: -3.6, z1: 2.6 };
  const PLANT_KEEPOUT = [{ x: -3.6, z: -1.5, r: 1.1 }, { x: 3.6, z: -1.5, r: 1.1 }];
  function keepOut(v) {
    if (v.x > KEEP_OUT.x0 && v.x < KEEP_OUT.x1 && v.z > KEEP_OUT.z0 && v.z < KEEP_OUT.z1) {
      const dLeft = Math.abs(v.x - KEEP_OUT.x0), dRight = Math.abs(KEEP_OUT.x1 - v.x);
      const dBack = Math.abs(v.z - KEEP_OUT.z0), dFront = Math.abs(KEEP_OUT.z1 - v.z);
      const m = Math.min(dLeft, dRight, dBack, dFront);
      if (m === dLeft) v.x = KEEP_OUT.x0 - 0.05;
      else if (m === dRight) v.x = KEEP_OUT.x1 + 0.05;
      else if (m === dBack) v.z = KEEP_OUT.z0 - 0.05;
      else v.z = KEEP_OUT.z1 + 0.05;
    }
    PLANT_KEEPOUT.forEach(function (c) {
      const dx = v.x - c.x, dz = v.z - c.z;
      const d = Math.sqrt(dx * dx + dz * dz);
      if (d < c.r && d > 0.0001) {
        v.x = c.x + (dx / d) * c.r;
        v.z = c.z + (dz / d) * c.r;
      }
    });
    v.x = Math.max(-12.2, Math.min(12.2, v.x));
    v.z = Math.max(-8.2, Math.min(9.0, v.z));
    return v;
  }
  // seated people get out of their chair along this offset, never through the desk
  const SEAT_EXIT_Z = 1.35;
  let keepOut2 = function (v) { return v; };
  keepOut2 = keepOut;
  function addRoamer(seed, tray, speed) {
    const person = makePerson(seed, false);
    person.userData.phase = Math.random() * 6.28;
    if (tray) person.add(trayMesh());
    person.userData.route = ROUTE.map(function (q) { return new THREE.Vector3(q[0], 0, q[1]); });
    person.userData.i = Math.floor(Math.random() * ROUTE.length);
    person.userData.speed = speed;
    person.userData.pauseUntil = 0;
    person.position.copy(person.userData.route[person.userData.i]);
    scene.add(person);
    roaming.push(person);
    return person;
  }
  addRoamer(3, true, 0.62);
  addRoamer(6, false, 0.85);

  function frame() {
    const dt = Math.min(clock.getDelta(), 0.05);
    const t = clock.elapsedTime;

    charByAgent.forEach(function (entry) {
      const m = entry.mesh;
      const u = m.userData;
      if (u.seated && u.mode && u.mode !== "sit") {
        if (u.mode === "rise") {
          setStanding(m, true);
          u.exitPoint = new THREE.Vector3(u.home.x, 0, u.home.z + SEAT_EXIT_Z * (u.home.z < 0 ? 1 : -1));
          u.mode = "leave";
        } else if (u.mode === "leave") {
          if (walkTo(m, u.exitPoint.x, u.exitPoint.z, dt, 0.95, t)) u.mode = "toTarget";
        } else if (u.mode === "toTarget") {
          if (!u.target) {
            const others = [];
            charByAgent.forEach(function (other) {
              if (other.mesh !== m && other.mesh.userData.mode !== "back") others.push(other.mesh);
            });
            const pick = others.length ? others[Math.floor(Math.random() * others.length)] : null;
            u.target = pick
              ? new THREE.Vector3(pick.position.x + (Math.random() - 0.5) * 0.9, 0,
                                  pick.position.z + 1.15)
              : new THREE.Vector3((Math.random() - 0.5) * 6, 0, 2.9);
            keepOut2(u.target);
          }
          if (walkTo(m, u.target.x, u.target.z, dt, 0.95, t)) {
            u.mode = "chat";
            u.chatUntil = t + 5 + Math.random() * 7;
          }
        } else if (u.mode === "chat") {
          m.position.y = Math.sin(t * 1.4 + u.phase) * 0.005;
          u.head.rotation.y = Math.sin(t * 1.9 + u.phase) * 0.4;
          u.head.rotation.x = 0.05 + Math.sin(t * 1.1 + u.phase) * 0.08;
          u.hair.rotation.copy(u.head.rotation);
          u.armL.rotation.x = -0.35 + Math.sin(t * 2.6 + u.phase) * 0.28;
          u.armR.rotation.x = -0.2 - Math.sin(t * 2.1 + u.phase) * 0.22;
          u.armL.rotation.z = 0.16;
          u.armR.rotation.z = -0.16;
          if (u.legL) u.legL.rotation.x = 0;
          if (u.legR) u.legR.rotation.x = 0;
          if (t > u.chatUntil) {
            u.mode = "back";
            u.target = null;
            u.exitPoint = new THREE.Vector3(u.home.x, 0, u.home.z + SEAT_EXIT_Z * (u.home.z < 0 ? 1 : -1));
          }
        } else if (u.mode === "back") {
          if (walkTo(m, u.exitPoint.x, u.exitPoint.z, dt, 1.0, t)) {
            if (walkTo(m, u.home.x, u.home.z, dt, 1.0, t)) {
              m.position.y = 0;
              setStanding(m, false);
              u.mode = "sit";
              u.target = null;
              u.breakAt = t + 45 + Math.random() * 90;
            }
          }
        }
      } else if (u.seated) {
        if (u.breakAt === undefined) u.breakAt = t + 18 + Math.random() * 55;
        if (t > u.breakAt) u.mode = "rise";
        const typing = u.working !== false;
        const speed = typing ? 14 : 4;
        const amp = typing ? 0.5 : 0.1;
        if (u.stretchAt === undefined) u.stretchAt = t + 14 + Math.random() * 26;
        const stretching = t > u.stretchAt && t < u.stretchAt + 2.6;
        if (t > u.stretchAt + 2.6) u.stretchAt = t + 20 + Math.random() * 30;
        if (stretching) {
          const k = Math.sin((t - u.stretchAt) / 2.6 * Math.PI);
          u.armL.rotation.x = -0.95 - k * 1.5;
          u.armR.rotation.x = -0.95 - k * 1.5;
          u.armL.rotation.z = 0.12 + k * 0.35;
          u.armR.rotation.z = -0.12 - k * 0.35;
          u.head.rotation.x = 0.14 - k * 0.35;
          u.head.rotation.y = Math.sin(t * 0.7 + u.phase) * 0.05;
        } else {
          u.armL.rotation.x = -0.95 + Math.sin(t * speed + u.phase) * amp;
          u.armR.rotation.x = -0.95 - Math.sin(t * speed + u.phase + 0.6) * amp;
          u.armL.rotation.z = 0.12;
          u.armR.rotation.z = -0.12;
          u.head.rotation.x = 0.14 + Math.sin(t * 1.7 + u.phase) * 0.08;
          u.head.rotation.y = Math.sin(t * 0.55 + u.phase) * 0.3;
        }
        u.handL.position.set(-0.2, u.armL.position.y - 0.2 + Math.sin(t * speed + u.phase) * 0.05,
          0.2 + Math.cos(t * speed + u.phase) * 0.05);
        u.handR.position.set(0.2, u.armR.position.y - 0.2 - Math.sin(t * speed + u.phase + 0.6) * 0.05,
          0.2 - Math.cos(t * speed + u.phase + 0.6) * 0.05);
        u.hair.rotation.copy(u.head.rotation);
        u.hair.position.copy(u.head.position);
        u.torso.rotation.z = Math.sin(t * 1.1 + u.phase) * 0.03;
        u.torso.rotation.x = (typing ? 0.06 : 0) + Math.sin(t * 0.9 + u.phase) * 0.02;
        m.position.y = Math.sin(t * 1.3 + u.phase) * 0.008;
      } else {
        if (!u.target || u.target.distanceTo(m.position) < 0.25) {
          u.target = walkTargets[Math.floor(Math.random() * walkTargets.length)].clone();
        }
        const d = u.target.distanceTo(m.position);
        if (d > 0.05) {
          const dir = u.target.clone().sub(m.position).normalize();
          m.position.addScaledVector(dir, Math.min(dt * 1.15, d));
          m.rotation.y = Math.atan2(dir.x, dir.z);
          m.position.y = Math.abs(Math.sin(t * 7 + u.phase)) * 0.03;
          if (u.legL) u.legL.rotation.x = Math.sin(t * 7 + u.phase) * 0.45;
          if (u.legR) u.legR.rotation.x = -Math.sin(t * 7 + u.phase) * 0.45;
          u.armL.rotation.x = Math.sin(t * 7 + u.phase) * 0.4;
          u.armR.rotation.x = -Math.sin(t * 7 + u.phase) * 0.4;
        }
      }
    });

    // people walking the floor
    roaming.forEach(function (person) {
      const u = person.userData;
      if (t < u.pauseUntil) {
        person.position.y = Math.sin(t * 1.6 + u.phase) * 0.004;
        return;
      }
      const target = u.route[u.i];
      const d = target.distanceTo(person.position);
      if (d < 0.08) {
        u.i = (u.i + 1) % u.route.length;
        if (Math.random() < 0.45) u.pauseUntil = t + 2 + Math.random() * 6;
        return;
      }
      const dir = target.clone().sub(person.position).normalize();
      person.position.addScaledVector(dir, Math.min(dt * u.speed, d));
      keepOut(person.position);
      const want = Math.atan2(dir.x, dir.z);
      let diff = want - person.rotation.y;
      while (diff > Math.PI) diff -= Math.PI * 2;
      while (diff < -Math.PI) diff += Math.PI * 2;
      person.rotation.y += diff * Math.min(1, dt * 6);
      const step = t * 6.5 + u.phase;
      person.position.y = Math.abs(Math.sin(step)) * 0.035;
      if (u.legL) u.legL.rotation.x = Math.sin(step) * 0.5;
      if (u.legR) u.legR.rotation.x = -Math.sin(step) * 0.5;
      u.armL.rotation.x = Math.sin(step) * 0.35;
      u.armR.rotation.x = -Math.sin(step) * 0.35;
      u.armL.rotation.z = 0.1;
      u.armR.rotation.z = -0.1;
      u.head.rotation.y = Math.sin(t * 0.5 + u.phase) * 0.25;
      u.hair.rotation.copy(u.head.rotation);
    });

    renderer.render(scene, camera);
    requestAnimationFrame(frame);
  }
  frame();

  return {
    sync: sync,
    resize: resize,
    setActivity: function (deptId, text) {
      charByAgent.forEach(function (entry) {
        if (entry.agent && entry.agent.department === deptId) {
          entry.mesh.userData.bubble = text;
          entry.mesh.userData.bubbleUntil = performance.now() + 7000;
        }
      });
    },
    anchorFor: function (agentId) {
      const entry = charByAgent.get(agentId);
      if (!entry) return null;
      const v = entry.mesh.position.clone();
      v.y += 1.75;
      v.project(camera);
      const rect = canvas.getBoundingClientRect();
      return {
        x: (v.x * 0.5 + 0.5) * rect.width,
        y: (-v.y * 0.5 + 0.5) * rect.height,
        text: entry.mesh.userData.bubble,
      };
    },
  };
}


/* =====================================================================
   Ghar Leads live 3D hero (Dec 2026)
   Real-time WebGL scene: live staff, talking receptionist, walkers,
   backend-driven status + click-to-profile. No static poster layer.
   ===================================================================== */
export function initHero3D(opts) {
  const canvas = opts.canvas;
  const renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true, alpha: false, powerPreference: "high-performance" });
  const isSmall = (window.innerWidth || 1200) < 760;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, isSmall ? 1.15 : 1.6));
  renderer.shadowMap.enabled = !isSmall;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.12;
  renderer.setClearColor(0x060d1b, 1);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#060d1b");
  scene.fog = new THREE.Fog("#071120", 17, 36);

  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 80);
  camera.position.set(0, 2.34, 10.4);
  camera.lookAt(0.08, 1.52, -1.2);

  /* ---------- lighting ---------- */
  scene.add(new THREE.HemisphereLight("#a8c8ff", "#2a1812", 0.9));
  scene.add(new THREE.AmbientLight("#6f8ec4", 0.28));
  const key = new THREE.DirectionalLight("#ffe4c4", 2.25);
  key.position.set(-5, 8.5, 7);
  key.castShadow = !isSmall;
  if (key.castShadow) {
    key.shadow.mapSize.set(1024, 1024);
    key.shadow.camera.left = -8; key.shadow.camera.right = 8;
    key.shadow.camera.top = 8; key.shadow.camera.bottom = -3;
    key.shadow.camera.near = 1; key.shadow.camera.far = 30;
    key.shadow.bias = -0.0006;
  }
  scene.add(key);
  const fillBlue = new THREE.DirectionalLight("#4c8cff", 1.15);
  fillBlue.position.set(7, 5, 2);
  scene.add(fillBlue);
  const rimWarm = new THREE.DirectionalLight("#ff8f3d", 0.65);
  rimWarm.position.set(-3, 4, -6);
  scene.add(rimWarm);
  [-2.45, -0.9, 0.55].forEach(function (x) {
    const l = new THREE.PointLight("#ff7a22", 10, 5.5, 2);
    l.position.set(x, 0.55, -0.3);
    scene.add(l);
  });
  const keySpot = new THREE.SpotLight("#fff1dc", 24, 12, Math.PI / 4.2, 0.55, 1.3);
  keySpot.position.set(-1.2, 4.6, 2.4);
  keySpot.target.position.set(-1.1, 1.4, -1.3);
  scene.add(keySpot, keySpot.target);

  /* ---------- small 3D helpers ---------- */
  function pvTex(w, h, draw) {
    const c = document.createElement("canvas"); c.width = w; c.height = h;
    const ctx = c.getContext("2d"); draw(ctx, w, h);
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    return t;
  }
  function rr(ctx, x, y, w, h, r) {
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.lineTo(x + w - r, y); ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r); ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h); ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r); ctx.lineTo(x, y + r); ctx.quadraticCurveTo(x, y, x + r, y); ctx.closePath();
  }
  function pvTube(parent, a, b, r, material) {
    const dir = b.clone().sub(a); const len = dir.length();
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(r, r, len, 6), material);
    mesh.position.copy(a).addScaledVector(dir, 0.5);
    mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
    parent.add(mesh); return mesh;
  }
  function floorTexture() {
    return pvTex(1024, 1024, function (ctx, w, h) {
      const g = ctx.createLinearGradient(0, 0, w, h);
      g.addColorStop(0, "#0b1322"); g.addColorStop(0.45, "#101b30"); g.addColorStop(1, "#090f1b");
      ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
      for (let i = 0; i < 80; i++) {
        ctx.beginPath(); let x = Math.random() * w, y = Math.random() * h;
        ctx.moveTo(x, y);
        for (let k = 0; k < 4; k++) { x += (Math.random() - 0.5) * 220; y += (Math.random() - 0.5) * 80; ctx.lineTo(x, y); }
        ctx.strokeStyle = "rgba(150,180,230," + (0.025 + Math.random() * 0.06) + ")";
        ctx.lineWidth = 1 + Math.random() * 2; ctx.stroke();
      }
      ctx.strokeStyle = "rgba(255,255,255,.035)"; ctx.lineWidth = 2;
      for (let i = 0; i <= 4; i++) { ctx.beginPath(); ctx.moveTo(i * w / 4, 0); ctx.lineTo(i * w / 4, h); ctx.stroke(); }
      for (let i = 0; i <= 4; i++) { ctx.beginPath(); ctx.moveTo(0, i * h / 4); ctx.lineTo(w, i * h / 4); ctx.stroke(); }
    });
  }
  function skylineTexture() {
    return pvTex(1536, 640, function (ctx, w, h) {
      const g = ctx.createLinearGradient(0, 0, 0, h);
      g.addColorStop(0, "#050c1d"); g.addColorStop(0.42, "#0b2148"); g.addColorStop(0.72, "#1d4b86"); g.addColorStop(1, "#4a6a95");
      ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
      const glow = ctx.createRadialGradient(w * 0.65, h * 0.72, 10, w * 0.65, h * 0.72, 420);
      glow.addColorStop(0, "rgba(255,145,70,.5)"); glow.addColorStop(0.45, "rgba(70,120,220,.18)"); glow.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = glow; ctx.fillRect(0, 0, w, h);
      for (let layer = 0; layer < 3; layer++) {
        const baseY = h * (0.62 + layer * 0.09); let x = -30;
        const col = ["rgba(10,22,46,.95)", "rgba(7,17,38,.98)", "rgba(4,10,24,1)"][layer];
        while (x < w + 40) {
          const bw = 38 + Math.random() * 74, bh = (80 + Math.random() * 210) * (1 - layer * 0.12);
          ctx.fillStyle = col; ctx.fillRect(x, baseY - bh, bw, bh + h);
          if (layer < 2) {
            for (let wy = baseY - bh + 14; wy < baseY - 8; wy += 16) {
              for (let wx = x + 8; wx < x + bw - 8; wx += 14) {
                if (Math.random() > 0.48) { ctx.fillStyle = Math.random() > 0.72 ? "rgba(255,191,110,.8)" : "rgba(130,190,255,.55)"; ctx.fillRect(wx, wy, 5, 7); }
              }
            }
          }
          x += bw + 10 + Math.random() * 24;
        }
      }
      ctx.fillStyle = "rgba(255,150,70,.12)"; ctx.fillRect(0, h - 70, w, 70);
    });
  }
  function slatTexture() {
    return pvTex(512, 512, function (ctx, w, h) {
      const g = ctx.createLinearGradient(0, 0, w, 0); g.addColorStop(0, "#2b160d"); g.addColorStop(0.5, "#4c2515"); g.addColorStop(1, "#2a140c");
      ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
      for (let x = 0; x < w; x += 32) {
        ctx.fillStyle = "rgba(0,0,0,.45)"; ctx.fillRect(x, 0, 9, h);
        ctx.fillStyle = "rgba(255,160,95,.12)"; ctx.fillRect(x + 20, 0, 4, h);
      }
    });
  }
  function screenTexture(i) {
    return pvTex(512, 320, function (ctx, w, h) {
      const g = ctx.createLinearGradient(0, 0, w, h); g.addColorStop(0, "#0b1b3a"); g.addColorStop(1, "#071226");
      ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = i % 2 ? "rgba(255,138,42,.92)" : "rgba(80,160,255,.92)"; rr(ctx, 24, 22, 180, 14, 7); ctx.fill();
      ctx.fillStyle = "rgba(255,255,255,.35)"; rr(ctx, 220, 25, 90, 8, 4); ctx.fill();
      const cols = ["#3f8cff", "#ff9a3d", "#42d392", "#8c6dff"];
      for (let b = 0; b < 4; b++) {
        const bh = 34 + ((i * 37 + b * 53) % 110);
        ctx.fillStyle = cols[(b + i) % cols.length]; ctx.globalAlpha = 0.85;
        rr(ctx, 32 + b * 54, h - 38 - bh, 34, bh, 7); ctx.fill();
      }
      ctx.globalAlpha = 1; ctx.fillStyle = "rgba(255,255,255,.14)";
      for (let l = 0; l < 8; l++) { rr(ctx, 272, 78 + l * 23, 160 + ((i * 13 + l * 29) % 50), 7, 3); ctx.fill(); }
      ctx.fillStyle = "rgba(255,150,70,.75)"; rr(ctx, 272, 270, 120, 26, 8); ctx.fill();
    });
  }
  function brandWallTexture() {
    return pvTex(1400, 300, function (ctx, w, h) {
      ctx.clearRect(0, 0, w, h);
      // flame-like mark
      const ig = ctx.createLinearGradient(80, 40, 210, 230); ig.addColorStop(0, "#ff9a36"); ig.addColorStop(.55, "#ff6a00"); ig.addColorStop(1, "#2f7dff");
      ctx.fillStyle = ig; ctx.beginPath(); ctx.moveTo(148, 36); ctx.bezierCurveTo(104, 104, 70, 120, 84, 186); ctx.bezierCurveTo(96, 244, 198, 254, 220, 178); ctx.bezierCurveTo(232, 130, 180, 112, 148, 36); ctx.fill();
      ctx.fillStyle = "#081528"; ctx.beginPath(); ctx.moveTo(152, 108); ctx.bezierCurveTo(128, 146, 128, 188, 161, 204); ctx.bezierCurveTo(190, 194, 196, 154, 168, 128); ctx.closePath(); ctx.fill();
      ctx.fillStyle = "#f6ead8"; ctx.font = "700 128px Sora, Inter, Arial, sans-serif"; ctx.textBaseline = "middle";
      ctx.fillText("Ghar Leads", 266, 128);
      ctx.fillStyle = "rgba(225,208,185,.86)"; ctx.font = "600 34px Inter, Arial, sans-serif";
      ctx.fillText("R E A L   E S T A T E   ·   A I   T E A M", 274, 224);
    });
  }
  function deskLogoTexture() {
    return pvTex(1024, 300, function (ctx, w, h) {
      ctx.clearRect(0, 0, w, h);
      const ig = ctx.createLinearGradient(70, 30, 190, 230); ig.addColorStop(0, "#ff9a36"); ig.addColorStop(.6, "#f06400"); ig.addColorStop(1, "#2f6bff");
      ctx.fillStyle = ig; ctx.beginPath(); ctx.moveTo(132, 40); ctx.bezierCurveTo(88, 110, 62, 128, 76, 194); ctx.bezierCurveTo(90, 246, 190, 252, 208, 180); ctx.bezierCurveTo(218, 134, 170, 116, 132, 40); ctx.fill();
      ctx.fillStyle = "#572b18"; ctx.font = "800 132px Sora, Inter, Arial, sans-serif"; ctx.textBaseline = "middle";
      ctx.fillText("Ghar Leads", 242, 124);
      ctx.fillStyle = "rgba(87,43,24,.82)"; ctx.font = "600 30px Inter, Arial, sans-serif";
      ctx.fillText("REAL ESTATE · AI TEAM", 248, 222);
    });
  }
  function logoBadgeTexture() {
    return pvTex(256, 320, function (ctx, w, h) {
      ctx.clearRect(0, 0, w, h);
      const ig = ctx.createLinearGradient(60, 40, 190, 230); ig.addColorStop(0, "#ff9a36"); ig.addColorStop(1, "#2f6bff");
      ctx.fillStyle = ig; ctx.beginPath(); ctx.moveTo(128, 42); ctx.bezierCurveTo(88, 102, 72, 128, 84, 184); ctx.bezierCurveTo(96, 236, 174, 238, 188, 178); ctx.bezierCurveTo(196, 136, 158, 118, 128, 42); ctx.fill();
      ctx.fillStyle = "rgba(255,255,255,.9)"; ctx.font = "700 28px Sora, Inter, Arial"; ctx.textAlign = "center"; ctx.fillText("GHAR LEADS", 128, 286);
    });
  }

  /* ---------- office environment ---------- */
  const floorTex = floorTexture(); floorTex.wrapS = floorTex.wrapT = THREE.RepeatWrapping; floorTex.repeat.set(5, 5);
  const floorMat = new THREE.MeshPhysicalMaterial({ map: floorTex, color: 0xffffff, roughness: 0.24, metalness: 0.58, clearcoat: 0.82, clearcoatRoughness: 0.2 });
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(34, 28), floorMat);
  floor.rotation.x = -Math.PI / 2; floor.position.set(0, 0, -5); floor.receiveShadow = true; scene.add(floor);

  function glowDecal(x, z, color, sx, sz, opacity) {
    const tex = pvTex(256, 256, function (ctx) {
      const g = ctx.createRadialGradient(128, 128, 0, 128, 128, 128); g.addColorStop(0, color); g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g; ctx.fillRect(0, 0, 256, 256);
    });
    const m = new THREE.Mesh(new THREE.PlaneGeometry(sx, sz), new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: opacity, blending: THREE.AdditiveBlending, depthWrite: false }));
    m.rotation.x = -Math.PI / 2; m.position.set(x, 0.012, z); scene.add(m); return m;
  }
  glowDecal(-1.15, -0.25, "rgba(255,122,32,.9)", 9, 6, 0.42);
  glowDecal(3.6, -4.2, "rgba(45,110,255,.55)", 10, 8, 0.3);

  const backWall = new THREE.Mesh(new THREE.BoxGeometry(30, 9, 0.3), new THREE.MeshStandardMaterial({ color: "#07101e", roughness: 0.9 }));
  backWall.position.set(0, 4.4, -10.7); scene.add(backWall);

  // warm wood slat wall behind reception
  const slatWall = new THREE.Mesh(new THREE.PlaneGeometry(9.4, 5.6), new THREE.MeshStandardMaterial({ map: slatTexture(), roughness: 0.72, metalness: 0.08, emissive: "#2a1409", emissiveIntensity: 0.35 }));
  slatWall.position.set(-2.6, 2.9, -8.8); scene.add(slatWall);
  const slatShelf = new THREE.Mesh(new THREE.BoxGeometry(9.6, 0.12, 0.25), new THREE.MeshStandardMaterial({ color: "#1b0f0a", roughness: 0.6 }));
  slatShelf.position.set(-2.6, 5.55, -8.65); scene.add(slatShelf);
  const wallWash = new THREE.PointLight("#ff9b4a", 20, 8, 2); wallWash.position.set(-2.8, 4.6, -7.6); scene.add(wallWash);
  const brandWall = new THREE.Mesh(new THREE.PlaneGeometry(4.3, 1.64), new THREE.MeshBasicMaterial({ map: brandWallTexture(), transparent: true, toneMapped: false, depthWrite: false }));
  brandWall.position.set(-2.35, 4.22, -8.58); brandWall.visible = false; scene.add(brandWall);
  const pvLogoTexLoader = new THREE.TextureLoader();

  // dusk skyline glass wall on right/back
  const skyTexture = skylineTexture();
  const skyPlane = new THREE.Mesh(new THREE.PlaneGeometry(21, 8.2), new THREE.MeshBasicMaterial({ map: skyTexture, toneMapped: false }));
  skyPlane.position.set(4.6, 3.4, -10.45); scene.add(skyPlane);
  const glassMat = new THREE.MeshPhysicalMaterial({ color: "#8cc4ff", transparent: true, opacity: 0.08, roughness: 0.08, metalness: 0.25 });
  const skyGlass = new THREE.Mesh(new THREE.PlaneGeometry(21, 8.2), glassMat); skyGlass.position.set(4.6, 3.4, -10.32); scene.add(skyGlass);
  const mullionMat = new THREE.MeshStandardMaterial({ color: "#060b13", roughness: 0.35, metalness: 0.65 });
  for (let x = -4.2; x <= 15; x += 2.35) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(0.11, 8.2, 0.14), mullionMat); m.position.set(x, 3.4, -10.28); scene.add(m);
  }
  [0.8, 5.0, 7.55].forEach(function (y) { const m = new THREE.Mesh(new THREE.BoxGeometry(21, 0.09, 0.16), mullionMat); m.position.set(4.6, y, -10.27); scene.add(m); });

  // blue-lit glass meeting rooms on right mid-ground
  const frameBlue = new THREE.MeshBasicMaterial({ color: "#4a7699", transparent: true, opacity: 0.32, depthWrite: false, toneMapped: true });
  const glassRoomMat = new THREE.MeshPhysicalMaterial({ color: "#73b4ff", transparent: true, opacity: 0.08, roughness: 0.12, metalness: 0.1 });
  function glassRoom(cx, cz, w, h, d) {
    const g = new THREE.Group(); g.position.set(cx, 0, cz);
    const back = new THREE.Mesh(new THREE.PlaneGeometry(w, h), glassRoomMat); back.position.set(0, h / 2, -d / 2); g.add(back);
    const side = new THREE.Mesh(new THREE.PlaneGeometry(d, h), glassRoomMat); side.rotation.y = Math.PI / 2; side.position.set(-w / 2, h / 2, 0); g.add(side);
    [-w / 2, w / 2].forEach(function (x) { const p = new THREE.Mesh(new THREE.BoxGeometry(0.045, h, 0.045), frameBlue); p.position.set(x, h / 2, d / 2); g.add(p); });
    const top = new THREE.Mesh(new THREE.BoxGeometry(w, 0.045, 0.045), frameBlue); top.position.set(0, h, d / 2); g.add(top);
    const mid = new THREE.Mesh(new THREE.BoxGeometry(w, 0.03, 0.03), frameBlue); mid.position.set(0, 1.65, d / 2); g.add(mid);
    scene.add(g); return g;
  }
  glassRoom(6.4, -7.5, 3.4, 3.2, 4.2);
  glassRoom(9.4, -6.8, 2.6, 3.1, 3.2);

  // ceiling and wood beams
  const ceil = new THREE.Mesh(new THREE.BoxGeometry(32, 0.25, 24), new THREE.MeshStandardMaterial({ color: "#050a13", roughness: 0.92 }));
  ceil.position.set(0, 6.55, -4.5); scene.add(ceil);
  [-2.2, -4.4, -6.6, -8.6].forEach(function (z) {
    const beam = new THREE.Mesh(new THREE.BoxGeometry(30, 0.2, 0.24), new THREE.MeshStandardMaterial({ color: "#442718", roughness: 0.72 }));
    beam.position.set(0, 6.25, z); scene.add(beam);
  });
  function linearLight(x, z, len, intensity) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(len, 0.055, 0.11), new THREE.MeshBasicMaterial({ color: "#ffb36b", toneMapped: false }));
    m.position.set(x, 6.05, z); scene.add(m);
    const l = new THREE.PointLight("#ff8d3a", intensity, 8, 2); l.position.set(x, 5.6, z); scene.add(l);
  }
  linearLight(-4.8, -2.4, 3.8, 12); linearLight(-1.2, -5.4, 4.5, 11); linearLight(3.7, -3.2, 4.6, 15); linearLight(6.8, -6.6, 3.4, 10);
  function ringLight(x, y, z, r) {
    const ring = new THREE.Mesh(new THREE.TorusGeometry(r, 0.032, 8, 40), new THREE.MeshBasicMaterial({ color: "#fff0d8", toneMapped: false }));
    ring.rotation.x = Math.PI / 2; ring.position.set(x, y, z); scene.add(ring);
    const wire = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 1.2, 6), new THREE.MeshStandardMaterial({ color: "#111" }));
    wire.position.set(x, y + 0.62, z); scene.add(wire);
    const l = new THREE.PointLight("#ffe9c9", 5, 5.5, 2); l.position.set(x, y - 0.15, z); scene.add(l);
  }
  ringLight(1.35, 4.45, -5.3, 0.62); ringLight(3.2, 4.5, -4.9, 0.56); ringLight(4.9, 4.35, -5.7, 0.6);

  // floor plants
  [[-4.9, -1.9, 1.75], [-3.9, -7.5, 1.4], [6.9, -3.3, 1.6], [1.25, -9.4, 1.3], [5.7, -9.2, 1.45]].forEach(function (p) {
    const pl = makePlant(p[2]); pl.position.set(p[0], 0, p[1]); scene.add(pl);
  });

  /* ---------- reception desk ---------- */
  const deskCenterX = -1.15, deskCenterZ = -1.9;
  const deskShell = new THREE.Group(); deskShell.position.set(deskCenterX, 0, deskCenterZ); deskShell.scale.z = 0.55;
  const marbleMat = new THREE.MeshPhysicalMaterial({ map: marbleTexture(), color: 0xffffff, roughness: 0.26, metalness: 0.06, clearcoat: 0.55, clearcoatRoughness: 0.25 });
  const skirt = new THREE.Mesh(new THREE.CylinderGeometry(3.08, 3.08, 1.03, 56, 1, true, -Math.PI * 0.57, Math.PI * 1.14), marbleMat);
  skirt.position.y = 0.515; skirt.castShadow = true; skirt.receiveShadow = true; deskShell.add(skirt);
  const topRing = new THREE.Mesh(new THREE.RingGeometry(2.45, 3.1, 64, 2), marbleMat);
  topRing.rotation.x = -Math.PI / 2; topRing.position.y = 1.065; topRing.receiveShadow = true; deskShell.add(topRing);
  const innerLip = new THREE.Mesh(new THREE.CylinderGeometry(2.45, 2.45, 0.06, 56, 1, true, -Math.PI * 0.57, Math.PI * 1.14), new THREE.MeshStandardMaterial({ color: "#e9e4e6", roughness: 0.4 }));
  innerLip.position.y = 1.03; deskShell.add(innerLip);
  const deskBase = new THREE.Mesh(new THREE.CylinderGeometry(3.02, 3.02, 0.08, 56, 1, true, -Math.PI * 0.57, Math.PI * 1.14), new THREE.MeshStandardMaterial({ color: "#151a24", roughness: 0.35, metalness: 0.5 }));
  deskBase.position.y = 0.1; deskShell.add(deskBase);
  scene.add(deskShell);
  // orange neon under-desk arc (elliptical following shell)
  const neon = new THREE.Mesh(new THREE.TorusGeometry(3.04, 0.026, 8, 90, Math.PI * 0.86), new THREE.MeshBasicMaterial({ color: "#ff7a1c", toneMapped: false }));
  neon.rotation.x = -Math.PI / 2; neon.rotation.z = Math.PI * 0.57; neon.position.set(deskCenterX, 0.115, deskCenterZ); neon.scale.z = 0.55; scene.add(neon);
  // second subtle blue rim on left inside
  const innerGlow = new THREE.Mesh(new THREE.TorusGeometry(2.47, 0.015, 6, 60, Math.PI), new THREE.MeshBasicMaterial({ color: "#4b9dff", toneMapped: false }));
  innerGlow.rotation.x = -Math.PI / 2; innerGlow.rotation.z = 0; innerGlow.position.set(deskCenterX, 1.03, deskCenterZ); innerGlow.scale.z = 0.55; scene.add(innerGlow);
  // crisp brand on desk front
  const deskLogo = new THREE.Mesh(new THREE.PlaneGeometry(1.22, 0.462), new THREE.MeshBasicMaterial({ map: deskLogoTexture(), transparent: true, toneMapped: false, depthWrite: false }));
  deskLogo.position.set(deskCenterX, 0.61, deskCenterZ + 3.09 * 0.55 + 0.012); scene.add(deskLogo);
  /* brand desk logo stays the generated Ghar Leads texture */

  // desk props (unscaled world coords)
  const props = new THREE.Group(); props.position.set(deskCenterX, 1.1, deskCenterZ); scene.add(props);
  // slim white laptop
  const lapBase = new THREE.Mesh(new THREE.BoxGeometry(0.58, 0.022, 0.38), new THREE.MeshStandardMaterial({ color: "#e8ebf2", roughness: 0.35, metalness: 0.25 }));
  lapBase.position.set(-1.45, 0.02, 0.12); lapBase.castShadow = true; props.add(lapBase);
  const lapLid = new THREE.Mesh(new THREE.BoxGeometry(0.58, 0.34, 0.018), new THREE.MeshStandardMaterial({ color: "#dce1eb", roughness: 0.3, metalness: 0.35 }));
  lapLid.position.set(-1.45, 0.19, -0.06); lapLid.rotation.x = -0.28; lapLid.castShadow = true; props.add(lapLid);
  const lapScreenMat = new THREE.MeshBasicMaterial({ map: screenTexture(0), toneMapped: false });
  const lapScreen = new THREE.Mesh(new THREE.PlaneGeometry(0.52, 0.29), lapScreenMat); lapScreen.position.set(-1.45, 0.19, -0.046); lapScreen.rotation.x = -0.28; props.add(lapScreen);
  // coffee cup
  const cup = new THREE.Group(); cup.position.set(0.88, 0.02, 0.22); props.add(cup);
  const cupBody = new THREE.Mesh(new THREE.CylinderGeometry(0.065, 0.052, 0.14, 16), new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.35 })); cupBody.position.y = 0.07; cupBody.castShadow = true; cup.add(cupBody);
  const coffee = new THREE.Mesh(new THREE.CylinderGeometry(0.052, 0.052, 0.006, 16), new THREE.MeshStandardMaterial({ color: "#3b2114", roughness: 0.3 })); coffee.position.y = 0.141; cup.add(coffee);
  const handle = new THREE.Mesh(new THREE.TorusGeometry(0.042, 0.012, 6, 14, Math.PI * 1.35), new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.35 })); handle.position.set(0.065, 0.075, 0); handle.rotation.z = -0.5; cup.add(handle);
  // small desk plant
  const deskPlant = makePlant(0.38); deskPlant.position.set(-2.08, 0.0, -0.12); props.add(deskPlant);
  // tablet / phone
  const tab = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.018, 0.18), new THREE.MeshStandardMaterial({ color: "#141a26", roughness: 0.22, metalness: 0.5 })); tab.position.set(0.35, 0.02, 0.1); tab.rotation.y = 0.25; props.add(tab);
  const tabScreen = new THREE.Mesh(new THREE.PlaneGeometry(0.22, 0.14), new THREE.MeshBasicMaterial({ color: "#3c79ff", toneMapped: false })); tabScreen.rotation.x = -Math.PI / 2; tabScreen.rotation.z = 0.25; tabScreen.position.set(0.35, 0.032, 0.1); props.add(tabScreen);

  /* ---------- human builder ---------- */
  const SKINS = ["#f0c8a4", "#e6b38c", "#d49b73", "#f6d6b9", "#c98f64", "#e8bb93"];
  const HAIRC = ["#1d1713", "#2c1e15", "#12100e", "#3b2418", "#241811"];
  function buildHuman(cfg) {
    cfg = cfg || {};
    const g = new THREE.Group();
    const female = !!cfg.female, seated = !!cfg.seated;
    const seed = cfg.seed || 0;
    const skinM = new THREE.MeshStandardMaterial({ color: cfg.skin || SKINS[seed % SKINS.length], roughness: 0.58 });
    const shirtM = new THREE.MeshStandardMaterial({ color: cfg.shirt || "#27456f", roughness: 0.72 });
    const jacketM = new THREE.MeshStandardMaterial({ color: cfg.jacket || cfg.shirt || "#1d2a44", roughness: 0.74 });
    const pantsM = new THREE.MeshStandardMaterial({ color: cfg.pants || "#1c2536", roughness: 0.86 });
    const hairM = new THREE.MeshStandardMaterial({ color: cfg.hair || HAIRC[seed % HAIRC.length], roughness: 0.88 });
    const lipCol = cfg.lip || (female ? "#b34e5d" : "#8f534b");
    const lipM = new THREE.MeshStandardMaterial({ color: lipCol, roughness: 0.55 });

    const torsoCenter = seated ? 0.95 : 1.21;
    const torsoLen = seated ? 0.30 : 0.36;
    const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.175, torsoLen, 6, 14), jacketM);
    torso.position.y = torsoCenter; torso.scale.set(female ? 0.93 : 1.05, 1, 0.76); torso.castShadow = !isSmall; g.add(torso);

    // blouse / shirt insert
    if (cfg.blouse) {
      const blouseShape = new THREE.Shape();
      blouseShape.moveTo(-0.055, 0.09); blouseShape.lineTo(0.055, 0.09); blouseShape.lineTo(0.012, -0.075); blouseShape.lineTo(-0.012, -0.075); blouseShape.closePath();
      const blouse = new THREE.Mesh(new THREE.ShapeGeometry(blouseShape), new THREE.MeshStandardMaterial({ color: cfg.blouse, roughness: 0.6 }));
      blouse.position.set(0, torsoCenter + 0.14, 0.136); g.add(blouse);
      // lapels
      [-1, 1].forEach(function (s) {
        const lap = new THREE.Mesh(new THREE.BoxGeometry(0.036, 0.20, 0.018), new THREE.MeshStandardMaterial({ color: "#0d121b", roughness: 0.7 }));
        lap.position.set(s * 0.07, torsoCenter + 0.11, 0.14); lap.rotation.z = s * 0.18; g.add(lap);
      });
    }
    // lanyard + badge
    if (cfg.lanyard !== false) {
      const blue = new THREE.MeshStandardMaterial({ color: "#2e75ff", roughness: 0.6 });
      const topY = torsoCenter + torsoLen / 2 + 0.15;
      [-1, 1].forEach(function (s) {
        pvTube(g, new THREE.Vector3(s * 0.07, topY, 0.105), new THREE.Vector3(s * 0.024, torsoCenter + 0.045, 0.152), 0.008, blue);
      });
      const badge = new THREE.Group(); badge.position.set(0, torsoCenter + 0.0, 0.153); g.add(badge);
      const card = new THREE.Mesh(new THREE.BoxGeometry(0.078, 0.105, 0.014), new THREE.MeshStandardMaterial({ color: "#f7f8fb", roughness: 0.42 }));
      badge.add(card);
      const stripe = new THREE.Mesh(new THREE.BoxGeometry(0.078, 0.025, 0.016), new THREE.MeshStandardMaterial({ color: cfg.shirt || "#2a6bff", roughness: 0.5 })); stripe.position.y = 0.036; badge.add(stripe);
      const bite = new THREE.Mesh(new THREE.BoxGeometry(0.032, 0.032, 0.017), new THREE.MeshStandardMaterial({ color: "#1c4fd6", roughness: 0.5 })); bite.position.y = -0.018; badge.add(bite);
    }

    // neck + head
    const neckY = torsoCenter + torsoLen / 2 + 0.19;
    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.062, 0.09, 10), skinM);
    neck.position.y = neckY; g.add(neck);
    const headGroup = new THREE.Group(); headGroup.position.y = neckY + 0.135; g.add(headGroup);
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.15, 24, 18), skinM);
    head.scale.set(0.95, 1.06, 0.94); head.castShadow = !isSmall; headGroup.add(head);
    [-1, 1].forEach(function (s) { const ear = new THREE.Mesh(new THREE.SphereGeometry(0.032, 8, 6), skinM); ear.position.set(s * 0.147, -0.005, 0); ear.scale.set(0.55, 1, 0.8); headGroup.add(ear); });
    const hairCap = new THREE.Mesh(new THREE.SphereGeometry(0.158, 24, 14, 0, Math.PI * 2, 0, Math.PI * 0.57), hairM);
    hairCap.position.y = 0.018; hairCap.rotation.x = -0.10; hairCap.castShadow = !isSmall; headGroup.add(hairCap);
    if (cfg.longHair) {
      const backHair = new THREE.Mesh(new THREE.CapsuleGeometry(0.135, 0.24, 6, 12), hairM);
      backHair.position.set(0, -0.185, -0.075); backHair.scale.set(1.12, 0.95, 0.64); headGroup.add(backHair);
      [-1, 1].forEach(function (s) { const lock = new THREE.Mesh(new THREE.CapsuleGeometry(0.038, 0.21, 4, 8), hairM); lock.position.set(s * 0.145, -0.10, 0.03); lock.rotation.z = s * 0.08; headGroup.add(lock); });
      const bun = new THREE.Mesh(new THREE.SphereGeometry(0.075, 12, 10), hairM); bun.position.set(0, 0.10, -0.12); bun.scale.set(1, 0.85, 0.8); headGroup.add(bun);
    } else if (cfg.curly) {
      for (let i = 0; i < 8; i++) {
        const a = i / 8 * Math.PI * 2; const puff = new THREE.Mesh(new THREE.SphereGeometry(0.065, 8, 6), hairM);
        puff.position.set(Math.cos(a) * 0.13, 0.1 + Math.sin(a * 2) * 0.02, Math.sin(a) * 0.11); headGroup.add(puff);
      }
    }
    if (cfg.beard) {
      const beard = new THREE.Mesh(new THREE.SphereGeometry(0.105, 14, 10, 0, Math.PI * 2, Math.PI * 0.5, Math.PI * 0.32), hairM);
      beard.position.set(0, -0.055, 0.045); beard.scale.set(0.9, 0.72, 0.85); headGroup.add(beard);
    }

    // face
    const eyeWhite = new THREE.MeshStandardMaterial({ color: "#f7f5ef", roughness: 0.35 });
    const eyeDark = new THREE.MeshStandardMaterial({ color: "#1b1410", roughness: 0.3 });
    const eyes = [];
    [-1, 1].forEach(function (s) {
      const eg = new THREE.Group(); eg.position.set(s * 0.054, 0.022, 0.130); headGroup.add(eg);
      const sc = new THREE.Mesh(new THREE.SphereGeometry(0.034, 12, 10), eyeWhite); sc.scale.set(1, 1, 0.55); eg.add(sc);
      const ir = new THREE.Mesh(new THREE.SphereGeometry(0.018, 10, 8), eyeDark); ir.position.set(s * 0.003, 0, 0.019); eg.add(ir);
      const brow = new THREE.Mesh(new THREE.BoxGeometry(0.065, 0.011, 0.012), hairM); brow.position.set(s * 0.054, 0.075, 0.142); brow.rotation.z = -s * 0.10; headGroup.add(brow);
      eyes.push(eg);
    });
    const nose = new THREE.Mesh(new THREE.SphereGeometry(0.028, 10, 8), skinM); nose.position.set(0, -0.012, 0.150); nose.scale.set(0.62, 0.95, 0.78); headGroup.add(nose);
    const mouth = new THREE.Mesh(new THREE.SphereGeometry(0.035, 12, 8), lipM); mouth.position.set(0, -0.070, 0.137); mouth.scale.set(1.05, 0.30, 0.36); headGroup.add(mouth);
    if (female) {
      [-1, 1].forEach(function (s) { const er = new THREE.Mesh(new THREE.TorusGeometry(0.022, 0.006, 5, 10), new THREE.MeshStandardMaterial({ color: "#e3b15a", roughness: 0.3, metalness: 0.8 })); er.position.set(s * 0.148, -0.055, 0.015); er.rotation.y = Math.PI / 2; headGroup.add(er); });
    }
    if (cfg.glasses) {
      [-1, 1].forEach(function (s) {
        const rim = new THREE.Mesh(new THREE.TorusGeometry(0.045, 0.008, 5, 16), new THREE.MeshStandardMaterial({ color: "#151312", roughness: 0.4 }));
        rim.position.set(s * 0.055, 0.02, 0.158); rim.scale.set(1, 0.8, 1); headGroup.add(rim);
      });
      const bridge = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.008, 0.008), new THREE.MeshStandardMaterial({ color: "#151312" })); bridge.position.set(0, 0.025, 0.158); headGroup.add(bridge);
    }

    // arms
    const shoulderY = torsoCenter + torsoLen / 2 + 0.055;
    const armMat = cfg.blouse ? jacketM : shirtM;
    function makeArm(side) {
      const sh = new THREE.Group(); sh.position.set(side * (female ? 0.205 : 0.232), shoulderY, 0); g.add(sh);
      const upper = new THREE.Mesh(new THREE.CapsuleGeometry(0.05, 0.23, 4, 8), armMat); upper.position.y = -0.145; upper.castShadow = !isSmall; sh.add(upper);
      const el = new THREE.Group(); el.position.y = -0.295; sh.add(el);
      const fore = new THREE.Mesh(new THREE.CapsuleGeometry(0.043, 0.21, 4, 8), armMat); fore.position.y = -0.13; fore.castShadow = !isSmall; el.add(fore);
      if (cfg.blouse) { const cuff = new THREE.Mesh(new THREE.CylinderGeometry(0.048, 0.045, 0.035, 8), new THREE.MeshStandardMaterial({ color: "#f6f6f8", roughness: 0.5 })); cuff.position.y = -0.245; el.add(cuff); }
      const hand = new THREE.Mesh(new THREE.SphereGeometry(0.052, 8, 6), skinM); hand.position.y = -0.272; el.add(hand);
      sh.rotation.z = side * 0.06;
      return { shoulder: sh, elbow: el, side: side };
    }
    const armL = makeArm(-1), armR = makeArm(1);

    // legs
    let legL = new THREE.Group(), legR = new THREE.Group();
    let kneeL = null, kneeR = null;
    if (seated) {
      [-1, 1].forEach(function (s) {
        const thigh = new THREE.Mesh(new THREE.CapsuleGeometry(0.075, 0.24, 4, 8), pantsM); thigh.rotation.x = Math.PI / 2; thigh.position.set(s * 0.095, 0.53, 0.22); g.add(thigh);
        const shin = new THREE.Mesh(new THREE.CapsuleGeometry(0.058, 0.24, 4, 8), pantsM); shin.position.set(s * 0.095, 0.29, 0.41); g.add(shin);
        const shoe = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.075, 0.25), new THREE.MeshStandardMaterial({ color: "#12151c", roughness: 0.6 })); shoe.position.set(s * 0.095, 0.05, 0.47); g.add(shoe);
      });
    } else {
      function makeLeg(side) {
        const hip = new THREE.Group(); hip.position.set(side * 0.095, 0.84, 0); g.add(hip);
        const thigh = new THREE.Mesh(new THREE.CapsuleGeometry(0.074, 0.29, 4, 8), pantsM); thigh.position.y = -0.22; thigh.castShadow = !isSmall; hip.add(thigh);
        const knee = new THREE.Group(); knee.position.y = -0.42; hip.add(knee);
        const shin = new THREE.Mesh(new THREE.CapsuleGeometry(0.056, 0.29, 4, 8), pantsM); shin.position.y = -0.17; shin.castShadow = !isSmall; knee.add(shin);
        const shoe = new THREE.Mesh(new THREE.BoxGeometry(0.145, 0.08, 0.27), new THREE.MeshStandardMaterial({ color: "#11141b", roughness: 0.58 })); shoe.position.set(0, -0.345, 0.065); knee.add(shoe);
        return { hip: hip, knee: knee };
      }
      const l = makeLeg(-1), r = makeLeg(1); legL = l.hip; kneeL = l.knee; legR = r.hip; kneeR = r.knee;
    }

    return {
      group: g, torso: torso, headGroup: headGroup, eyes: eyes, mouth: mouth,
      armL: armL.shoulder, armR: armR.shoulder, elbowL: armL.elbow, elbowR: armR.elbow,
      legL: legL, legR: legR, kneeL: kneeL, kneeR: kneeR,
      baseTorsoY: torsoCenter, phase: (cfg.seed || 0) * 1.71,
      talkUntil: 0, nextBlink: performance.now() + Math.random() * 4000, working: false,
      sphere: new THREE.Sphere(new THREE.Vector3(0, 1.05, 0), 0.55)
    };
  }

  function makeHeroChair() {
    const g = new THREE.Group();
    const dark = new THREE.MeshStandardMaterial({ color: "#121b2e", roughness: 0.72 });
    const metal = new THREE.MeshStandardMaterial({ color: "#2a303a", roughness: 0.35, metalness: 0.65 });
    const seat = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.075, 0.48), dark); seat.position.y = 0.47; seat.castShadow = !isSmall; g.add(seat);
    const back = new THREE.Mesh(new THREE.CapsuleGeometry(0.235, 0.33, 4, 10), dark); back.position.set(0, 0.86, -0.235); back.scale.set(1, 0.95, 0.24); back.castShadow = !isSmall; g.add(back);
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 0.38, 8), metal); post.position.y = 0.26; g.add(post);
    for (let i = 0; i < 5; i++) { const a = i / 5 * Math.PI * 2; const leg = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.04, 0.055), metal); leg.position.set(Math.cos(a) * 0.15, 0.045, Math.sin(a) * 0.15); leg.rotation.y = -a; g.add(leg); }
    return g;
  }

  /* ---------- characters ---------- */
  const receptionist = (function () {
    const h = buildHuman({ female: true, jacket: "#121722", blouse: "#f4f1ea", skin: "#e8b48d", hair: "#1d1512", longHair: true, lip: "#b74859", seed: 2 });
    h.group.scale.setScalar(1.22);
    h.group.position.set(-1.08, 0, -0.98);
    h.group.rotation.y = 0.03;
    h.kind = "receptionist";
    h.cfg = { female: true, jacket: "#121722", blouse: "#f4f1ea", skin: "#e8b48d", hair: "#1d1512", longHair: true, lip: "#b74859", seed: 2 };
    h.phase = 0.6;
    h.armL.rotation.x = -0.20; h.elbowL.rotation.x = -0.50;
    h.armR.rotation.x = -0.20; h.elbowR.rotation.x = -0.50;
    scene.add(h.group);
    return h;
  })();
  receptionist.group.traverse(function (o) { if (o.isMesh) o.userData.rig = receptionist; });

  function registerRig(rig, kind) {
    rig.kind = kind;
    rig.group.traverse(function (o) { if (o.isMesh) o.userData.rig = rig; });
    rig.group.userData.rig = rig;
  }
  registerRig(receptionist, "receptionist");


  /* ---------- workstations + seated staff ---------- */
  function makeWorkstation(x, z, i, cfg) {
    const g = new THREE.Group(); g.position.set(x, 0, z); scene.add(g);
    const topMat = new THREE.MeshStandardMaterial({ color: "#241b15", roughness: 0.46, metalness: 0.15 });
    const top = new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.06, 0.6), topMat); top.position.y = 0.75; top.castShadow = !isSmall; top.receiveShadow = true; g.add(top);
    const legMat = new THREE.MeshStandardMaterial({ color: "#10151f", roughness: 0.4, metalness: 0.55 });
    [-0.65, 0.65].forEach(function (sx) { const leg = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.72, 0.44), legMat); leg.position.set(sx, 0.36, 0); g.add(leg); });
    const led = new THREE.Mesh(new THREE.BoxGeometry(1.25, 0.022, 0.025), new THREE.MeshBasicMaterial({ color: "#3e8dff", toneMapped: false }));
    led.position.set(0, 0.705, 0.305); g.add(led);
    const drawer = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.32, 0.48), new THREE.MeshStandardMaterial({ color: "#181b22", roughness: 0.55 })); drawer.position.set(0.53, 0.48, 0); g.add(drawer);

    // monitor facing +z (worker looks -z from camera side)
    const mon = new THREE.Group(); mon.position.set(0, 0.78, -0.14); g.add(mon);
    const stand = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.025, 0.15), legMat); stand.position.y = 0.012; mon.add(stand);
    const arm = new THREE.Mesh(new THREE.BoxGeometry(0.055, 0.17, 0.055), legMat); arm.position.y = 0.09; mon.add(arm);
    const frame = new THREE.Mesh(new THREE.BoxGeometry(0.66, 0.41, 0.035), new THREE.MeshStandardMaterial({ color: "#0c1019", roughness: 0.35, metalness: 0.5 })); frame.position.y = 0.33; mon.add(frame);
    const screenMat = new THREE.MeshBasicMaterial({ map: screenTexture(i + 1), toneMapped: false });
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(0.59, 0.34), screenMat); screen.position.set(0, 0.33, 0.021); mon.add(screen);
    const glow = new THREE.PointLight(i % 2 ? "#ff9a3d" : "#4c8eff", 1.1, 2.4, 2); glow.position.set(0, 0.34, 0.4); mon.add(glow);

    const kb = new THREE.Mesh(new THREE.BoxGeometry(0.43, 0.022, 0.14), new THREE.MeshStandardMaterial({ color: "#10141d", roughness: 0.5 })); kb.position.set(0, 0.79, 0.14); g.add(kb);
    const mouse = new THREE.Mesh(new THREE.SphereGeometry(0.045, 8, 6), new THREE.MeshStandardMaterial({ color: "#11151d", roughness: 0.4 })); mouse.scale.set(1, 0.45, 1.4); mouse.position.set(0.34, 0.79, 0.14); g.add(mouse);
    const mug = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.042, 0.11, 10), new THREE.MeshStandardMaterial({ color: i % 2 ? "#ff8a3d" : "#f3f4f8", roughness: 0.4 })); mug.position.set(-0.5, 0.83, 0.1); g.add(mug);
    const pad = new THREE.Mesh(new THREE.BoxGeometry(0.25, 0.015, 0.2), new THREE.MeshStandardMaterial({ color: "#e4e8f2", roughness: 0.7 })); pad.position.set(-0.55, 0.785, -0.06); pad.rotation.y = 0.18; g.add(pad);

    const wz = z + 0.69;
    const chair = makeHeroChair(); chair.position.set(x, 0, wz); chair.rotation.y = Math.PI; scene.add(chair);
    const rigCfg = Object.assign({ seated: true, seed: i + 3, lanyard: true }, cfg || {});
    const rig = buildHuman(rigCfg);
    rig.cfg = rigCfg;
    rig.group.position.set(x, 0, wz); rig.group.rotation.y = Math.PI; rig.group.scale.setScalar(0.96); scene.add(rig.group);
    registerRig(rig, "seated");
    rig.armL.rotation.x = -1.05; rig.armR.rotation.x = -0.96; rig.elbowL.rotation.x = -0.74; rig.elbowR.rotation.x = -0.82;
    rig.typingPhase = i * 1.37; rig.screenMat = screenMat; rig.monitorGlow = glow; rig.workstation = g;
    return rig;
  }

  const seatedRigs = [];
  const seatDefs = [
    [0.58, -4.95, { female: true, shirt: "#dbe4f3", jacket: "#dbe4f3", blouse: false, blouse: "#ffffff", hair: "#2a1b14", longHair: true, lip: "#b5505f", glasses: false }],
    [1.88, -4.98, { female: false, shirt: "#1f4f9a", jacket: "#1f4f9a", hair: "#171310", glasses: true }],
    [3.18, -4.94, { female: false, shirt: "#0f766e", jacket: "#0f766e", hair: "#2b1d14", beard: true }],
    [4.48, -4.97, { female: true, shirt: "#6d48c9", jacket: "#6d48c9", hair: "#20140f", longHair: true, lip: "#ad4a5a" }],
    [0.95, -8.02, { female: false, shirt: "#b45309", jacket: "#b45309", hair: "#1b1512", curly: true }],
    [2.55, -8.05, { female: true, shirt: "#2b6cb0", jacket: "#2b6cb0", blouse: false, hair: "#3a2418", longHair: true, lip: "#b54d60", glasses: true }],
    [4.15, -8.00, { female: false, shirt: "#334155", jacket: "#334155", hair: "#151210", beard: true }]
  ];
  seatDefs.forEach(function (d, i) { seatedRigs.push(makeWorkstation(d[0], d[1], i, d[2])); });

  /* ---------- two standing colleagues talking ---------- */
  function makeStander(cfg, pos, yaw) {
    const rig = buildHuman(cfg); rig.group.position.copy(pos); rig.group.rotation.y = yaw; rig.group.scale.setScalar(0.98); scene.add(rig.group);
    rig.cfg = cfg;
    registerRig(rig, "stander"); rig.homeYaw = yaw; rig.homePos = pos.clone(); rig.gestureUntil = 0; rig.nextGesture = performance.now() + Math.random() * 2500;
    return rig;
  }
  const standerA = makeStander({ female: true, shirt: "#f1f5fb", jacket: "#f1f5fb", pants: "#23314c", hair: "#221610", longHair: true, lip: "#b14c5e", seed: 9, glasses: true }, new THREE.Vector3(3.06, 0, -3.22), 1.78);
  const standerB = makeStander({ female: false, shirt: "#dd6b20", jacket: "#dd6b20", pants: "#1a2233", hair: "#191411", seed: 10, beard: false }, new THREE.Vector3(3.63, 0, -3.52), -1.34);
  [standerA, standerB].forEach(function (r) { r.armL.rotation.x = -0.25; r.armR.rotation.x = -0.3; r.elbowL.rotation.x = -0.55; r.elbowR.rotation.x = -0.65; });

  /* ---------- walking staff ---------- */
  const walker = buildHuman({ female: false, shirt: "#2563eb", jacket: "#2563eb", pants: "#1c2435", hair: "#17120f", seed: 12, glasses: false });
  walker.group.scale.setScalar(0.97); scene.add(walker.group); registerRig(walker, "walker");
  walker.cfg = { female: false, shirt: "#2563eb", jacket: "#2563eb", pants: "#1c2435", hair: "#17120f", seed: 12 };
  // tablet carried in front
  const carriedTablet = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.025, 0.36), new THREE.MeshStandardMaterial({ color: "#131923", roughness: 0.3, metalness: 0.4 }));
  carriedTablet.position.set(0, 1.04, 0.23); carriedTablet.rotation.x = -0.35; walker.group.add(carriedTablet);
  const tabletFace = new THREE.Mesh(new THREE.PlaneGeometry(0.24, 0.31), new THREE.MeshBasicMaterial({ map: screenTexture(4), toneMapped: false, side: THREE.DoubleSide }));
  tabletFace.position.set(0, 1.055, 0.248); tabletFace.rotation.x = -0.35; walker.group.add(tabletFace);
  walker.armL.rotation.x = -0.9; walker.armR.rotation.x = -0.92; walker.elbowL.rotation.x = -0.7; walker.elbowR.rotation.x = -0.68;
  const walkPoints = [new THREE.Vector3(1.78, 0, -2.52), new THREE.Vector3(2.58, 0, -2.78), new THREE.Vector3(2.55, 0, -3.55), new THREE.Vector3(1.74, 0, -3.32)];
  walker.walkIndex = 0; walker.walkPauseUntil = 0; walker.speed = 0.46; walker.group.position.copy(walkPoints[0]);
  walker.nextStop = performance.now() + 5000;

  /* ---------- DOM overlays projected from 3D ---------- */
  const heroEl = canvas.parentElement;
  const chatLayer = document.createElement("div"); chatLayer.className = "pv3d-chat-layer"; heroEl.appendChild(chatLayer);
  function makeSayEl() { const el = document.createElement("div"); el.className = "pv3d-say"; chatLayer.appendChild(el); return el; }
  standerA.sayEl = makeSayEl(); standerB.sayEl = makeSayEl();
  const tipEl = document.createElement("div"); tipEl.className = "pv3d-tip"; chatLayer.appendChild(tipEl);


  /* ---------- live sync + speech ---------- */
  const allRigs = [receptionist].concat(seatedRigs, [standerA, standerB, walker]);
  let employeesCache = [], liveSummary = {}, hoverRig = null, userInteracted = false;
  let greeted = false, namedGreeted = false, greetingIdx = 0, greetingTimer = null;
  let convNext = performance.now() + 3600;

  const DESIRED_DEPTS = ["lead_research", "outreach", "sales", "content", "calling", "lead_research", "outreach"];
  const assignPlan = seatedRigs.map(function (r, i) { return { rig: r, dept: DESIRED_DEPTS[i % DESIRED_DEPTS.length] }; })
    .concat([{ rig: standerA, dept: "sales" }, { rig: standerB, dept: "outreach" }, { rig: walker, dept: "content" }]);

  function isWorkingAgent(a) { return !!a && /work|busy|active/i.test(String(a.status || "")); }
  function agentLabel(a) {
    if (!a) return "AI specialist · loading live roster";
    var st = String(a.status || "—"); if (/^idle$/i.test(st)) st = "online";
    return (a.name || "Unnamed specialist") + " · " + (a.role || "AI specialist") + " · " + st;
  }

  function sync(employees, summary) {
    employeesCache = Array.isArray(employees) ? employees : [];
    liveSummary = summary || {};
    const used = {};
    const byId = {};
    employeesCache.forEach(function (e) { if (e && e.id != null) byId[String(e.id)] = e; });

    // keep receptionist stable; prefer a real female calling specialist on first assignment
    let rec = receptionist.agentId && byId[String(receptionist.agentId)];
    if (!rec) {
      const calling = employeesCache.filter(function (e) { return /call/i.test(String(e.department || "")); });
      rec = calling.find(function (e) { return /^(Priya|Ananya|Sneha|Kavita|Meera|Aisha|Neha|Riya|Pooja|Shreya|Nidhi|Simran|Isha|Tara|Zara|Diya|Komal|Sakshi)\b/i.test(String(e.name || "")); }) || calling[0] || employeesCache.find(function (e) { return /^[aeiou]?[a-z]+a\b/i.test(String(e.name || "")); }) || null;
    }
    if (rec) { receptionist.agent = rec; receptionist.agentId = String(rec.id); used[receptionist.agentId] = 1; }

    // preserve existing assignments first
    assignPlan.forEach(function (item) {
      const r = item.rig;
      if (r.agentId && byId[String(r.agentId)] && !used[String(r.agentId)]) { r.agent = byId[String(r.agentId)]; used[String(r.agentId)] = 1; }
    });
    // bucket remaining employees by department
    const byDept = {};
    employeesCache.forEach(function (e) { if (!e || used[String(e.id)]) return; const d = String(e.department || "other"); (byDept[d] = byDept[d] || []).push(e); });
    assignPlan.forEach(function (item) {
      const r = item.rig;
      if (r.agent) return;
      let pick = (byDept[item.dept] && byDept[item.dept].shift()) || null;
      if (!pick) {
        const keys = Object.keys(byDept);
        for (let i = 0; i < keys.length && !pick; i++) { if (byDept[keys[i]].length) pick = byDept[keys[i]].shift(); }
      }
      if (pick) { r.agent = pick; r.agentId = String(pick.id); used[String(pick.id)] = 1; }
      else { r.agent = null; r.agentId = null; }
    });

    allRigs.forEach(function (r) {
      if (!r.group.userData.origY) r.group.userData.origY = r.group.position.y;
      if (r.headBaseY == null) r.headBaseY = r.headGroup.position.y;
      const a = r.agent;
      r.working = isWorkingAgent(a);
      if (r.screenMat) { r.screenMat.color.setHex(r.working ? 0xffffff : 0xc9d7f2); if (r.monitorGlow) r.monitorGlow.intensity = r.working ? 1.65 : 0.95; }
    });

    if (receptionist.agent && !namedGreeted) {
      namedGreeted = true;
      setTimeout(function () { if (!document.hidden) runGreeting(false); }, 900);
    }
  }

  function speakText(text, rig, force) {
    const clean = String(text || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
    const dur = Math.min(9000, 1200 + clean.length * 52);
    if (rig) rig.talkUntil = performance.now() + dur;
    if (!(force || userInteracted)) return;
    if (!("speechSynthesis" in window)) return;
    try {
      const synth = window.speechSynthesis;
      synth.cancel();
      const u = new SpeechSynthesisUtterance(clean);
      u.lang = "en-IN"; u.rate = 0.95; u.pitch = 1.08;
      const voices = synth.getVoices ? synth.getVoices() : [];
      const voice = voices.find(function (v) { return /en-IN/i.test(v.lang) && /female|google|priya|heera|neerja/i.test(v.name); }) || voices.find(function (v) { return /en-IN/i.test(v.lang); }) || voices.find(function (v) { return /^en/i.test(v.lang); });
      if (voice) u.voice = voice;
      u.onend = function () { if (rig) rig.talkUntil = Math.min(rig.talkUntil || 0, performance.now() + 120); };
      synth.speak(u);
    } catch (e) {}
  }

  function greetingLine() {
    const a = receptionist.agent;
    const online = (liveSummary && (liveSummary.online != null ? liveSummary.online : liveSummary.total)) || employeesCache.length;
    const lines = [];
    if (a) lines.push({ title: "Hello Namaste!", body: "I am " + a.name + ", " + (a.role || "front desk specialist") + ". How can I help you today?" });
    else lines.push({ title: "Hello Namaste!", body: "Welcome to Ghar Leads. How can I help you today?" });
    lines.push({ title: "Live 3D office", body: "Click any teammate to open their live profile." });
    if (online) lines.push({ title: "Meet the team", body: online + " AI specialists across 6 departments are online." });
    lines.push({ title: "Talk to AI Assistant", body: "Ask about leads, property matches, site visits or follow-ups." });
    return lines[greetingIdx++ % lines.length];
  }

  function runGreeting(force) {
    greeted = true;
    const l = greetingLine();
    if (opts.onSay) opts.onSay(l.title, l.body);
    speakText(l.title + ". " + l.body, receptionist, !!force);
  }
  greetingTimer = setInterval(function () { if (!document.hidden) runGreeting(false); }, 7800);
  setTimeout(function () { if (!greeted && !document.hidden) runGreeting(false); }, 1700);

  /* ---------- colleague conversation ---------- */
  function convScript() {
    const a = standerA.agent, b = standerB.agent;
    const d = a && a.department ? a.department : (b && b.department ? b.department : "");
    const map = {
      lead_research: ["New prospect list ready?", "Verifying the contacts now."],
      outreach: ["Outreach batch ready?", "Final review is done — sending next."],
      sales: ["Client proposal ready?", "Almost done — sending in a minute."],
      calling: ["Call notes updated?", "Yes, all set for follow-up."],
      content: ["Post draft ready?", "Polishing the final copy now."]
    };
    return map[d] || ["Need a quick hand?", "On it — give me a minute."];
  }
  let convTimers = [];
  function startConversation() {
    const lines = convScript();
    const now = performance.now();
    standerA.talkUntil = now + 2300; standerB.talkUntil = now + 5200;
    if (standerA.sayEl) { standerA.sayEl.textContent = lines[0]; standerA.sayEl.classList.add("on"); }
    if (standerB.sayEl) standerB.sayEl.classList.remove("on");
    convTimers.forEach(clearTimeout); convTimers = [];
    convTimers.push(setTimeout(function () {
      if (document.hidden) return;
      if (standerA.sayEl) standerA.sayEl.classList.remove("on");
      // let A's bubble fade out fully before B's bubble fades in
      convTimers.push(setTimeout(function () {
        if (document.hidden) return;
        if (standerB.sayEl) { standerB.sayEl.textContent = lines[1]; standerB.sayEl.classList.add("on"); }
      }, 260));
    }, 2400));
    convTimers.push(setTimeout(function () { if (standerB.sayEl) standerB.sayEl.classList.remove("on"); }, 5400));
    standerA.gestureUntil = now + 2400; standerB.gestureUntil = now + 5200;
  }


  /* ---------- interaction + animation loop ---------- */
  allRigs.forEach(function (r) {
    r.headBaseY = r.headGroup.position.y; r.baseScale = r.group.scale.x;
    r.blinkUntil = 0; r.nextBlink = performance.now() + Math.random() * 3600; r.waveUntil = 0;
    if (!r.nextWave) r.nextWave = performance.now() + Math.random() * 5000;
  });
  receptionist.nextWave = performance.now() + 2000;

  const raycaster = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  let pointerX = 0, pointerY = 0, baseCamY = 2.34, baseCamZ = 10.4, lastMs = performance.now();
  let raf = 0;

  function pickRig(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    ndc.x = ((clientX - rect.left) / rect.width) * 2 - 1;
    ndc.y = -((clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(ndc, camera);
    const hits = raycaster.intersectObjects(allRigs.map(function (r) { return r.group; }), true);
    if (!hits.length) return null;
    let o = hits[0].object;
    while (o) { if (o.userData && o.userData.rig) return o.userData.rig; if (o.parent && o.parent.userData && o.parent.userData.rig) return o.parent.userData.rig; o = o.parent; }
    return null;
  }

  heroEl.addEventListener("pointerdown", function () {
    if (!userInteracted) { userInteracted = true; if (!greeted) greeted = true; runGreeting(true); }
  }, true);

  canvas.addEventListener("pointermove", function (ev) {
    const rect = canvas.getBoundingClientRect(); if (!rect.width || !rect.height) return;
    pointerX = Math.max(-1, Math.min(1, ((ev.clientX - rect.left) / rect.width) * 2 - 1));
    pointerY = Math.max(-1, Math.min(1, -(((ev.clientY - rect.top) / rect.height) * 2 - 1)));
    const r = pickRig(ev.clientX, ev.clientY);
    hoverRig = r && r.agent ? r : null;
    canvas.style.cursor = hoverRig ? "pointer" : "default";
  });
  canvas.addEventListener("pointerleave", function () { pointerX = 0; pointerY = 0; hoverRig = null; canvas.style.cursor = "default"; });
  canvas.addEventListener("click", function (ev) {
    const r = pickRig(ev.clientX, ev.clientY);
    if (!r || !r.agent) return;
    r.bumpUntil = performance.now() + 520;
    if (opts.onAgentClick) opts.onAgentClick(r.agentId);
    if (r === receptionist) {
      const text = "Namaste! Here is my live profile — " + receptionist.agent.name + ", " + (receptionist.agent.role || "AI specialist") + ".";
      if (opts.onSay) opts.onSay("Hello Namaste!", text);
      speakText(text, receptionist, true);
    }
  });

  function projectEl(el, rig, yOff) {
    if (!el) return;
    const v = new THREE.Vector3(); rig.group.getWorldPosition(v); v.y += yOff; v.project(camera);
    if (v.z > 1 || v.z < -1) { el.style.opacity = "0"; return; }
    const w = canvas.clientWidth, h = canvas.clientHeight;
    const sx = (v.x * 0.5 + 0.5) * w, sy = (-v.y * 0.5 + 0.5) * h;
    el.style.transform = "translate(" + sx.toFixed(1) + "px," + sy.toFixed(1) + "px) translate(-50%,-100%)";
  }

  function updateFace(rig, now, t, dt, lookYaw, lookPitch) {
    const blink = now < (rig.blinkUntil || 0) ? 0.14 : 1;
    rig.eyes.forEach(function (e) { e.scale.y += (blink - e.scale.y) * Math.min(1, dt * 18); });
    if (now > (rig.nextBlink || 0)) { rig.blinkUntil = now + 115; rig.nextBlink = now + 1900 + Math.random() * 3800; }
    if (now < (rig.talkUntil || 0)) {
      const m = 0.42 + Math.abs(Math.sin(t * 16.5 + rig.phase * 2)) * 0.82;
      rig.mouth.scale.y += (m - rig.mouth.scale.y) * Math.min(1, dt * 22);
      rig.mouth.scale.x += (1.06 - rig.mouth.scale.x) * Math.min(1, dt * 22);
    } else {
      rig.mouth.scale.y += (0.28 - rig.mouth.scale.y) * Math.min(1, dt * 10);
      rig.mouth.scale.x += (1.05 - rig.mouth.scale.x) * Math.min(1, dt * 10);
    }
    rig.headGroup.position.y = rig.headBaseY + Math.sin(t * 1.4 + rig.phase) * 0.004;
    if (lookYaw != null) rig.headGroup.rotation.y += (lookYaw - rig.headGroup.rotation.y) * Math.min(1, dt * 3.4);
    if (lookPitch != null) rig.headGroup.rotation.x += (lookPitch - rig.headGroup.rotation.x) * Math.min(1, dt * 3.0);
  }

  /* ---------- meeting mode: "sab log meeting mein aao" -> sab ek table par ---------- */
  let mtgOn = false, mtgMix = 0, mtgGroup = null;
  const mtgClones = [];
  const mtgSeats = (function () {
    const xs = [-0.44, 0.08, 0.6, 1.12, 1.64];
    const out = [];
    xs.forEach(function (x) { out.push({ x: x, z: 0.22, yaw: 0 }); });
    xs.forEach(function (x) { out.push({ x: x, z: 2.78, yaw: Math.PI }); });
    out.push({ x: -1.63, z: 1.5, yaw: Math.PI / 2 });
    out.push({ x: 2.83, z: 1.5, yaw: -Math.PI / 2 });
    return out;
  })();

  function buildMeetingTable() {
    if (mtgGroup) return;
    const g = new THREE.Group(); g.visible = false; scene.add(g);
    const wood = new THREE.MeshStandardMaterial({ color: "#1c2638", roughness: 0.32, metalness: 0.45 });
    const top = new THREE.Mesh(new THREE.BoxGeometry(3.1, 0.09, 1.2), wood); top.position.set(0.6, 0.76, 1.5); top.castShadow = !isSmall; g.add(top);
    const inlay = new THREE.Mesh(new THREE.BoxGeometry(2.96, 0.015, 1.06), new THREE.MeshStandardMaterial({ color: "#2a3a57", roughness: 0.28, metalness: 0.55 })); inlay.position.set(0.6, 0.812, 1.5); g.add(inlay);
    const legM = new THREE.MeshStandardMaterial({ color: "#0e1320", roughness: 0.4, metalness: 0.6 });
    [[-0.82, 1.02], [2.02, 1.02], [-0.82, 1.98], [2.02, 1.98]].forEach(function (p) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.72, 0.12), legM); leg.position.set(p[0], 0.36, p[1]); leg.castShadow = !isSmall; g.add(leg);
    });
    const strip = new THREE.Mesh(new THREE.BoxGeometry(2.9, 0.02, 0.05), new THREE.MeshBasicMaterial({ color: "#3e8dff", toneMapped: false })); strip.position.set(0.6, 0.035, 1.5); g.add(strip);
    mtgSeats.forEach(function (s) { const c = makeHeroChair(); c.position.set(s.x, 0, s.z); c.rotation.y = s.yaw; g.add(c); });
    mtgGroup = g;
  }

  function pvNormName(s) { return String(s || "").toLowerCase().replace(/[^a-z]/g, ""); }

  function meetingTalk(name) {
    if (!mtgOn) return;
    const want = pvNormName(name);
    mtgClones.forEach(function (r) { r.talkUntil = 0; });
    if (!want) return;
    mtgClones.forEach(function (r) {
      const a = r.meetSrc && r.meetSrc.agent; if (!a) return;
      const first = pvNormName(String(a.name || "").trim().split(/\s+/)[0]);
      if (first && (first === want || want.indexOf(first) === 0 || first.indexOf(want) === 0)) r.talkUntil = performance.now() + 14000;
    });
  }

  function meetingSet(on) {
    if (on === mtgOn) return;
    mtgOn = !!on;
    if (mtgOn) {
      buildMeetingTable();
      mtgGroup.visible = true;
      allRigs.forEach(function (r) { r.group.visible = false; if (r.sayEl) r.sayEl.style.display = "none"; });
      if (!mtgClones.length) {
        allRigs.forEach(function (src, i) {
          const seat = mtgSeats[i % mtgSeats.length];
          const cfg = Object.assign({}, src.cfg || {}, { seated: true, seed: i + 5 });
          cfg.seated = true;
          const rig = buildHuman(cfg);
          rig.group.position.set(seat.x, 0, seat.z);
          rig.group.rotation.y = seat.yaw;
          rig.group.scale.setScalar(0.94);
          scene.add(rig.group);
          rig.meetSrc = src; rig.meetSeat = seat; rig.talkUntil = 0;
          rig.agent = src.agent || null; rig.agentId = src.agentId || null;
          registerRig(rig, "meeting");
          mtgClones.push(rig);
        });
      }
      mtgClones.forEach(function (r) { r.group.visible = true; });
    } else {
      if (mtgGroup) mtgGroup.visible = false;
      mtgClones.forEach(function (r) { r.group.visible = false; });
      allRigs.forEach(function (r) { r.group.visible = true; if (r.sayEl) r.sayEl.style.display = ""; });
    }
  }

  function resizeScene() {
    const w = canvas.clientWidth || heroEl.clientWidth || window.innerWidth;
    const h = canvas.clientHeight || heroEl.clientHeight || window.innerHeight;
    if (!w || !h) return;
    const aspect = w / h; camera.aspect = aspect;
    if (aspect < 1.25) { camera.fov = 38; baseCamZ = 13.6; baseCamY = 2.62; }
    else { camera.fov = 32; baseCamZ = 10.4; baseCamY = 2.34; }
    camera.position.z = baseCamZ; camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  }
  if (window.ResizeObserver) { const ro = new ResizeObserver(resizeScene); ro.observe(heroEl); }
  window.addEventListener("resize", resizeScene);
  resizeScene(); setTimeout(resizeScene, 80);

  function frame() {
    raf = requestAnimationFrame(frame);
    const now = performance.now();
    let dt = (now - lastMs) / 1000; lastMs = now;
    if (document.hidden) return;
    if (!(dt > 0)) dt = 0.016; dt = Math.min(dt, 0.05);
    const t = now / 1000;

    camera.position.x += (pointerX * 0.26 - camera.position.x) * Math.min(1, dt * 1.9);
    camera.position.y += ((baseCamY - pointerY * 0.11) - camera.position.y) * Math.min(1, dt * 1.9);
    mtgMix += ((mtgOn ? 1 : 0) - mtgMix) * Math.min(1, dt * 2.2);
    camera.lookAt(0.08 + pointerX * 0.07 + mtgMix * 0.52, 1.52 - mtgMix * 0.36, -1.2 + mtgMix * 2.5);
    camera.updateMatrixWorld();

    // receptionist: live greeting, waving, talking, cursor tracking
    const rec = receptionist;
    rec.torso.position.y = rec.baseTorsoY + Math.sin(t * 1.35 + rec.phase) * 0.006;
    rec.torso.scale.y = 1 + Math.sin(t * 1.35 + rec.phase) * 0.008;
    const recYaw = Math.max(-0.42, Math.min(0.42, pointerX * 0.55)) + Math.sin(t * 0.6) * 0.05;
    const recPitch = Math.max(-0.18, Math.min(0.15, -pointerY * 0.18)) + 0.02;
    updateFace(rec, now, t, dt, recYaw, recPitch);
    if (now > rec.nextWave) { rec.waveUntil = now + 2400; rec.nextWave = now + 9500 + Math.random() * 4500; }
    const recTalking = now < (rec.talkUntil || 0);
    if (now < rec.waveUntil) {
      rec.armR.rotation.z = 1.92 + Math.sin(t * 8.5) * 0.28;
      rec.armR.rotation.x = -0.38;
      rec.elbowR.rotation.z = 0.28 + Math.sin(t * 8.5 + 0.6) * 0.28;
      rec.elbowR.rotation.x = -0.30;
      rec.armL.rotation.z += (-0.10 - rec.armL.rotation.z) * Math.min(1, dt * 4);
      rec.armL.rotation.x += (-0.20 - rec.armL.rotation.x) * Math.min(1, dt * 4);
      rec.elbowL.rotation.x += (-0.50 - rec.elbowL.rotation.x) * Math.min(1, dt * 4);
    } else if (recTalking) {
      rec.armR.rotation.z += ((0.46 + Math.sin(t * 2.6) * 0.18) - rec.armR.rotation.z) * Math.min(1, dt * 4);
      rec.armR.rotation.x += ((-0.48 + Math.sin(t * 3.2) * 0.13) - rec.armR.rotation.x) * Math.min(1, dt * 4);
      rec.elbowR.rotation.x += ((-0.78 + Math.sin(t * 3.4) * 0.16) - rec.elbowR.rotation.x) * Math.min(1, dt * 4);
      rec.elbowR.rotation.z += (0 - rec.elbowR.rotation.z) * Math.min(1, dt * 4);
      rec.armL.rotation.z += ((-0.38 + Math.sin(t * 2.3 + 0.8) * 0.14) - rec.armL.rotation.z) * Math.min(1, dt * 4);
      rec.armL.rotation.x += ((-0.36 + Math.sin(t * 2.8 + 0.4) * 0.12) - rec.armL.rotation.x) * Math.min(1, dt * 4);
      rec.elbowL.rotation.x += ((-0.72 + Math.sin(t * 3.1) * 0.14) - rec.elbowL.rotation.x) * Math.min(1, dt * 4);
    } else {
      rec.armR.rotation.z += (0.10 - rec.armR.rotation.z) * Math.min(1, dt * 4);
      rec.armR.rotation.x += ((-0.20 + Math.sin(t * 1.2) * 0.03) - rec.armR.rotation.x) * Math.min(1, dt * 4);
      rec.elbowR.rotation.x += (-0.50 - rec.elbowR.rotation.x) * Math.min(1, dt * 4);
      rec.elbowR.rotation.z += (0 - rec.elbowR.rotation.z) * Math.min(1, dt * 4);
      rec.armL.rotation.z += (-0.10 - rec.armL.rotation.z) * Math.min(1, dt * 4);
      rec.armL.rotation.x += ((-0.20 - Math.sin(t * 1.2) * 0.03) - rec.armL.rotation.x) * Math.min(1, dt * 4);
      rec.elbowL.rotation.x += (-0.50 - rec.elbowL.rotation.x) * Math.min(1, dt * 4);
    }

    // seated engineers typing faster when backend status is working
    seatedRigs.forEach(function (rig) {
      rig.torso.position.y = rig.baseTorsoY + Math.sin(t * 1.5 + rig.phase) * 0.005;
      rig.torso.scale.y = 1 + Math.sin(t * 1.5 + rig.phase) * 0.006;
      const rate = rig.working ? 9.2 : 4.6, amp = rig.working ? 0.14 : 0.085;
      rig.armL.rotation.x = -1.05 + Math.sin(t * rate + rig.typingPhase) * amp;
      rig.armR.rotation.x = -0.96 + Math.sin(t * rate + rig.typingPhase + Math.PI) * amp;
      rig.elbowL.rotation.x = -0.74 + Math.sin(t * rate + rig.typingPhase + 0.8) * amp * 0.8;
      rig.elbowR.rotation.x = -0.82 + Math.sin(t * rate + rig.typingPhase + 3.9) * amp * 0.8;
      const idleLook = rig.working ? Math.sin(t * 0.55 + rig.phase) * 0.05 : Math.sin(t * 0.42 + rig.phase * 1.3) * 0.32;
      updateFace(rig, now, t, dt, idleLook, rig.working ? 0.07 : 0.02);
      if (rig.monitorGlow && rig.working) rig.monitorGlow.intensity = 1.35 + Math.sin(t * 4.2 + rig.phase) * 0.28;
    });

    // standing pair chatting
    if (now > convNext) { startConversation(); convNext = now + 8800 + Math.random() * 2600; }
    [standerA, standerB].forEach(function (r) {
      r.group.position.y = r.homePos.y + Math.sin(t * 1.2 + r.phase) * 0.012;
      const baseYaw = r.homeYaw + Math.sin(t * 0.7 + r.phase) * 0.04;
      r.group.rotation.y += (baseYaw - r.group.rotation.y) * Math.min(1, dt * 3);
      const talking = now < (r.talkUntil || 0);
      r.torso.position.y = r.baseTorsoY + Math.sin(t * 1.4 + r.phase) * 0.005;
      if (talking) {
        r.armR.rotation.x = -0.95 + Math.sin(t * 6.2 + r.phase) * 0.30;
        r.armR.rotation.z = 0.36 + Math.sin(t * 4.4 + r.phase) * 0.16;
        r.elbowR.rotation.x = -0.62 + Math.sin(t * 5.1 + r.phase) * 0.22;
        r.armL.rotation.x = -0.30 + Math.sin(t * 2.1 + r.phase) * 0.10;
        r.elbowL.rotation.x = -0.58;
        updateFace(r, now, t, dt, Math.sin(t * 2.6) * 0.08, 0.03 + Math.sin(t * 2.5) * 0.04);
      } else {
        r.armR.rotation.x += ((-0.30 + Math.sin(t * 1.5 + r.phase) * 0.06) - r.armR.rotation.x) * Math.min(1, dt * 4);
        r.armR.rotation.z += (0.10 - r.armR.rotation.z) * Math.min(1, dt * 4);
        r.elbowR.rotation.x += (-0.65 - r.elbowR.rotation.x) * Math.min(1, dt * 4);
        r.armL.rotation.x += ((-0.25 - Math.sin(t * 1.5 + r.phase) * 0.05) - r.armL.rotation.x) * Math.min(1, dt * 4);
        r.elbowL.rotation.x += (-0.55 - r.elbowL.rotation.x) * Math.min(1, dt * 4);
        updateFace(r, now, t, dt, Math.sin(t * 0.5 + r.phase) * 0.14, 0.02);
      }
    });

    // roaming staff member carrying tablet
    if (now < walker.walkPauseUntil) {
      walker.group.position.y = Math.sin(t * 1.4 + walker.phase) * 0.012;
      walker.legL.rotation.x += (0 - walker.legL.rotation.x) * Math.min(1, dt * 5);
      walker.legR.rotation.x += (0 - walker.legR.rotation.x) * Math.min(1, dt * 5);
      if (walker.kneeL) walker.kneeL.rotation.x += (0 - walker.kneeL.rotation.x) * Math.min(1, dt * 5);
      if (walker.kneeR) walker.kneeR.rotation.x += (0 - walker.kneeR.rotation.x) * Math.min(1, dt * 5);
      walker.armL.rotation.x += (-0.9 - walker.armL.rotation.x) * Math.min(1, dt * 4);
      walker.armR.rotation.x += (-0.92 - walker.armR.rotation.x) * Math.min(1, dt * 4);
      updateFace(walker, now, t, dt, Math.sin(t * 0.8 + walker.phase) * 0.35, 0.02);
    } else {
      const target = walkPoints[walker.walkIndex], pos = walker.group.position;
      const dx = target.x - pos.x, dz = target.z - pos.z, dist = Math.sqrt(dx * dx + dz * dz);
      if (dist < 0.05) { walker.walkIndex = (walker.walkIndex + 1) % walkPoints.length; walker.walkPauseUntil = now + 800 + Math.random() * 1500; }
      else {
        const step = Math.min(dist, dt * walker.speed);
        pos.x += dx / dist * step; pos.z += dz / dist * step;
        pos.y = Math.abs(Math.sin(t * 6.8)) * 0.025;
        const want = Math.atan2(dx, dz); let diff = want - walker.group.rotation.y;
        while (diff > Math.PI) diff -= Math.PI * 2; while (diff < -Math.PI) diff += Math.PI * 2;
        walker.group.rotation.y += diff * Math.min(1, dt * 6);
        const sw = Math.sin(t * 6.8);
        walker.legL.rotation.x = sw * 0.55; walker.legR.rotation.x = -sw * 0.55;
        if (walker.kneeL) walker.kneeL.rotation.x = Math.max(0, -sw) * 0.5;
        if (walker.kneeR) walker.kneeR.rotation.x = Math.max(0, sw) * 0.5;
        walker.armL.rotation.x = -0.9 + sw * 0.10; walker.armR.rotation.x = -0.92 - sw * 0.10;
        updateFace(walker, now, t, dt, Math.sin(t * 0.5) * 0.16, 0.02);
      }
    }

    // meeting table: sab log ek table par, naam lene par wahi bolta hai
    if (mtgOn) {
      mtgClones.forEach(function (r) {
        r.agent = r.meetSrc.agent || null; r.agentId = r.meetSrc.agentId || null;
        r.torso.position.y = r.baseTorsoY + Math.sin(t * 1.4 + r.phase) * 0.006;
        r.torso.scale.y = 1 + Math.sin(t * 1.4 + r.phase) * 0.008;
        const talking = now < (r.talkUntil || 0);
        if (talking) {
          r.armR.rotation.x = -0.95 + Math.sin(t * 6.2 + r.phase) * 0.30;
          r.armR.rotation.z = 0.30 + Math.sin(t * 4.4 + r.phase) * 0.14;
          r.elbowR.rotation.x = -0.62 + Math.sin(t * 5.1 + r.phase) * 0.22;
          r.armL.rotation.x = -0.55 + Math.sin(t * 2.1 + r.phase) * 0.08;
          r.elbowL.rotation.x = -0.80;
          r.group.position.y = Math.abs(Math.sin(t * 4)) * 0.015;
          updateFace(r, now, t, dt, Math.sin(t * 2.6) * 0.08, 0.03 + Math.sin(t * 2.5) * 0.04);
        } else {
          r.armL.rotation.x += (-0.52 - r.armL.rotation.x) * Math.min(1, dt * 5);
          r.armR.rotation.x += (-0.52 - r.armR.rotation.x) * Math.min(1, dt * 5);
          r.elbowL.rotation.x += (-0.78 - r.elbowL.rotation.x) * Math.min(1, dt * 5);
          r.elbowR.rotation.x += (-0.78 - r.elbowR.rotation.x) * Math.min(1, dt * 5);
          r.armL.rotation.z += (0.05 - r.armL.rotation.z) * Math.min(1, dt * 5);
          r.armR.rotation.z += (-0.05 - r.armR.rotation.z) * Math.min(1, dt * 5);
          r.group.position.y *= 0.8;
          updateFace(r, now, t, dt, Math.sin(t * 0.5 + r.phase) * 0.16, 0.02);
        }
      });
    } else if (mtgClones.length) {
      mtgClones.forEach(function (r) { r.talkUntil = 0; });
    }

    // click bump feel
    allRigs.forEach(function (r) {
      if (now < (r.bumpUntil || 0)) { const p = Math.max(0, (r.bumpUntil - now) / 520); r.group.scale.setScalar(r.baseScale * (1 + Math.sin(p * Math.PI) * 0.04)); }
      else if (Math.abs(r.group.scale.x - r.baseScale) > 0.0001) r.group.scale.setScalar(r.baseScale);
    });

    // DOM speech bubbles + hover tooltip projected from 3D
    [standerA, standerB].forEach(function (r) { projectEl(r.sayEl, r, 2.60); });
    if (hoverRig && hoverRig.agent) {
      tipEl.textContent = agentLabel(hoverRig.agent);
      tipEl.classList.add("on");
      projectEl(tipEl, hoverRig, hoverRig.kind === "seated" ? 1.62 : hoverRig.kind === "walker" ? 1.95 : hoverRig.kind === "receptionist" ? 1.98 : 1.92);
    } else tipEl.classList.remove("on");

    renderer.render(scene, camera);
  }

  requestAnimationFrame(frame);

  return {
    sync: sync,
    resize: resizeScene,
    say: function () { runGreeting(true); },
    meeting: function (on) { meetingSet(on !== false); },
    talk: function (name) { meetingTalk(name); },
    dispose: function () {
      cancelAnimationFrame(raf); clearInterval(greetingTimer);
      convTimers.forEach(clearTimeout);
      window.removeEventListener("resize", resizeScene);
      try { renderer.dispose(); } catch (e) {}
    }
  };
}

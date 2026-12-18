let THREE;
try {
  THREE = await import("https://unpkg.com/three@0.160.0/build/three.module.js");
} catch (err) {
  THREE = await import("./vendor/three.module.js");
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

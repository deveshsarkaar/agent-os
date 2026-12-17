let THREE;
try {
  THREE = await import("./vendor/three.module.js");
} catch (err) {
  THREE = await import("https://unpkg.com/three@0.160.0/build/three.module.js");
}

const PALETTE = ["#c8b6ff", "#b8e0ff", "#ffd6e7", "#c9f2d8", "#ffe6b8", "#d9d2ff", "#ffd0c4", "#c4ecff"];
const SKIN = ["#f2c9a0", "#e0a878", "#c98a5a", "#f7d9b8"];
const HAIR = ["#2b2b2b", "#4a2f1d", "#6b4a2f", "#1f1f1f"];

function label(text, color) {
  const c = document.createElement("canvas");
  c.width = 512; c.height = 128;
  const g = c.getContext("2d");
  g.fillStyle = "rgba(255,255,255,0.92)";
  g.beginPath();
  g.roundRect ? g.roundRect(6, 26, 500, 76, 38) : g.rect(6, 26, 500, 76);
  g.fill();
  g.strokeStyle = color; g.lineWidth = 4; g.stroke();
  g.fillStyle = "#2a2440";
  g.font = "600 46px Inter, system-ui, sans-serif";
  g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(text, 256, 64);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true }));
}

function makeCharacter(deptIndex, skinIndex) {
  const g = new THREE.Group();
  const shirt = new THREE.MeshStandardMaterial({ color: PALETTE[deptIndex % PALETTE.length], roughness: 0.75 });
  const skinMat = new THREE.MeshStandardMaterial({ color: SKIN[skinIndex % SKIN.length], roughness: 0.85 });
  const hairMat = new THREE.MeshStandardMaterial({ color: HAIR[skinIndex % HAIR.length], roughness: 0.9 });
  const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.34, 0.5, 6, 14), shirt);
  body.position.y = 0.72;
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.29, 20, 16), skinMat);
  head.position.y = 1.28;
  const hair = new THREE.Mesh(new THREE.SphereGeometry(0.3, 20, 12, 0, Math.PI * 2, 0, Math.PI * 0.55), hairMat);
  hair.position.y = 1.33;
  const armL = new THREE.Mesh(new THREE.CapsuleGeometry(0.09, 0.34, 4, 8), skinMat);
  const armR = armL.clone();
  armL.position.set(-0.42, 0.95, 0.1);
  armR.position.set(0.42, 0.95, 0.1);
  armL.rotation.z = 0.35; armR.rotation.z = -0.35;
  g.add(body, head, hair, armL, armR);
  g.userData = { armL, armR, body, head, phase: Math.random() * Math.PI * 2 };
  g.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = false; } });
  return g;
}

function makeDesk() {
  const g = new THREE.Group();
  const top = new THREE.Mesh(new THREE.BoxGeometry(1.9, 0.1, 0.95),
    new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.6 }));
  top.position.y = 0.72;
  const legMat = new THREE.MeshStandardMaterial({ color: "#d9d4ee", roughness: 0.7 });
  [[-0.8, -0.35], [0.8, -0.35], [-0.8, 0.35], [0.8, 0.35]].forEach(([x, z]) => {
    const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.045, 0.72, 8), legMat);
    leg.position.set(x, 0.36, z);
    g.add(leg);
  });
  const screen = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.4, 0.04),
    new THREE.MeshStandardMaterial({ color: "#2f6bff", emissive: "#2f6bff", emissiveIntensity: 0.35 }));
  screen.position.set(0, 1.0, -0.22);
  screen.rotation.x = -0.12;
  const chair = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.08, 0.6),
    new THREE.MeshStandardMaterial({ color: "#efe9ff", roughness: 0.8 }));
  chair.position.set(0, 0.45, 0.72);
  g.add(top, screen, chair);
  g.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  return g;
}

function makePlant() {
  const g = new THREE.Group();
  const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.17, 0.32, 12),
    new THREE.MeshStandardMaterial({ color: "#f0d3c0", roughness: 0.8 }));
  pot.position.y = 0.16;
  const leafMat = new THREE.MeshStandardMaterial({ color: "#7bc99a", roughness: 0.85 });
  for (let i = 0; i < 5; i++) {
    const leaf = new THREE.Mesh(new THREE.SphereGeometry(0.17, 10, 8), leafMat);
    const a = (i / 5) * Math.PI * 2;
    leaf.position.set(Math.cos(a) * 0.14, 0.45 + (i % 2) * 0.12, Math.sin(a) * 0.14);
    g.add(leaf);
  }
  g.add(pot);
  g.traverse((o) => { if (o.isMesh) o.castShadow = true; });
  return g;
}

export function initOffice3D({ canvas, departments, agents, onAgentClick }) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#f7f4ff");

  const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 200);
  camera.position.set(15.5, 13.5, 15.5);
  camera.lookAt(0, 0.6, 0);

  scene.add(new THREE.AmbientLight("#ffffff", 0.85));
  const sun = new THREE.DirectionalLight("#ffffff", 1.5);
  sun.position.set(9, 14, 8);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.camera.left = -16; sun.shadow.camera.right = 16;
  sun.shadow.camera.top = 16; sun.shadow.camera.bottom = -16;
  scene.add(sun);
  const fill = new THREE.DirectionalLight("#cfd8ff", 0.5);
  fill.position.set(-10, 8, -6);
  scene.add(fill);

  const floor = new THREE.Mesh(new THREE.BoxGeometry(21, 0.4, 13.5),
    new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.95 }));
  floor.position.y = -0.2;
  floor.receiveShadow = true;
  scene.add(floor);

  const depts = departments.slice(0, 8);
  const rooms = [];
  const charByAgent = new Map();
  const pickable = [];

  depts.forEach((dept, i) => {
    const col = i % 4;
    const row = Math.floor(i / 4);
    const x = -7.5 + col * 5;
    const z = row === 0 ? -3.1 : 3.1;

    const tile = new THREE.Mesh(new THREE.BoxGeometry(4.4, 0.08, 5.2),
      new THREE.MeshStandardMaterial({ color: new THREE.Color(PALETTE[i % PALETTE.length]).lerp(new THREE.Color("#ffffff"), 0.55), roughness: 0.95 }));
    tile.position.set(x, 0.05, z);
    tile.receiveShadow = true;
    scene.add(tile);

    const name = label(dept.name, PALETTE[i % PALETTE.length]);
    name.position.set(x, 2.55, z + 2.1);
    name.scale.set(2.6, 0.65, 1);
    scene.add(name);

    const desk = makeDesk();
    desk.position.set(x, 0, z - 0.7);
    scene.add(desk);

    const plantX = x + (col < 2 ? 1.75 : -1.75);
    const plant = makePlant();
    plant.position.set(plantX, 0, z + 1.9);
    scene.add(plant);

    rooms.push({ dept, x, z, name });
  });

  const deptIndex = new Map(depts.map((d, i) => [d.id, i]));

  function seatFor(agentId, indexInDept) {
    const idx = deptIndex.get(indexInDept) ?? 0;
    const room = rooms[idx] || rooms[0];
    const side = deptCount(rooms[idx]?.dept.id) % 2 === 0 ? -0.55 : 0.55;
    return {
      sit: new THREE.Vector3(room.x + side, 0, room.z + 0.15),
      stand: new THREE.Vector3(room.x + side * 1.3, 0, room.z + 1.35),
      room,
    };
  }

  function deptCount(deptId) {
    return visible.filter((a) => a.department === deptId).length;
  }

  let visible = [];

  function sync(nextAgents, activity) {
    visible = nextAgents.slice(0, 16);
    const seen = new Set();
    visible.forEach((agent, i) => {
      seen.add(agent.id);
      let entry = charByAgent.get(agent.id);
      const di = deptIndex.get(agent.department) ?? 0;
      const room = rooms[di] || rooms[0];
      const slot = i % 2;
      const x = room.x + (slot === 0 ? -1.05 : 1.05);
      const z = room.z + 0.25;
      if (!entry) {
        const mesh = makeCharacter(di, i);
        mesh.position.set(x, 0, z + 2.2);
        mesh.userData.agentId = agent.id;
        mesh.userData.home = new THREE.Vector3(x, 0, z);
        mesh.userData.phase = Math.random() * 6.28;
        scene.add(mesh);
        mesh.userData.room = room;
        entry = { mesh, agent, walking: true, t: 0 };
        charByAgent.set(agent.id, entry);
        pickable.push(mesh);
      }
      entry.agent = agent;
      entry.mesh.userData.target = new THREE.Vector3(x, 0, z);
      entry.mesh.userData.room = room;
      entry.mesh.userData.home = new THREE.Vector3(x, 0, z);
      entry.mesh.userData.working = agent.status === "working";
      entry.mesh.userData.activity = activity[agent.department] || entry.mesh.userData.activity;
    });
    charByAgent.forEach((entry, id) => {
      if (!seen.has(id)) {
        scene.remove(entry.mesh);
        charByAgent.delete(id);
        const i = pickable.indexOf(entry.mesh);
        if (i >= 0) pickable.splice(i, 1);
      }
    });
  }

  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  canvas.addEventListener("pointerdown", (ev) => {
    const rect = canvas.getBoundingClientRect();
    pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(pickable, true);
    if (!hits.length) return;
    let obj = hits[0].object;
    while (obj && !obj.userData.agentId) obj = obj.parent;
    if (obj && onAgentClick) onAgentClick(obj.userData.agentId);
  });

  const clock = new THREE.Clock();

  function resize() {
    const w = canvas.clientWidth || 900;
    const h = canvas.clientHeight || 520;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  window.addEventListener("resize", resize);
  resize();

  const CHAI_MS = 60000;          // demo hour; real schedule stays hourly
  let chaiAt = performance.now() + 12000;
  let chai = null;                 // {mesh, path, i, wait}

  function makeChaiWallah() {
    const g = new THREE.Group();
    const apron = new THREE.MeshStandardMaterial({ color: "#8fd3c7", roughness: 0.8 });
    const skin = new THREE.MeshStandardMaterial({ color: "#e2b48c", roughness: 0.9 });
    const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.32, 0.5, 6, 14), apron);
    body.position.y = 0.7;
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.27, 18, 14), skin);
    head.position.y = 1.24;
    const tray = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.05, 14),
      new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.6 }));
    tray.position.set(0, 1.0, 0.34);
    const cup = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.05, 0.1, 10),
      new THREE.MeshStandardMaterial({ color: "#f6e0c8" }));
    cup.position.set(0, 1.09, 0.34);
    g.add(body, head, tray, cup);
    g.traverse((o) => { if (o.isMesh) o.castShadow = true; });
    return g;
  }

  function startChaiRound() {
    if (chai) return;
    const mesh = makeChaiWallah();
    mesh.position.set(-8.6, 0, 5.6);
    scene.add(mesh);
    const path = [];
    charByAgent.forEach((entry) => {
      if (path.length >= 6) return;
      const p = entry.mesh.userData.home || entry.mesh.position;
      path.push(new THREE.Vector3(p.x + 0.9, 0, p.z + 0.75));
    });
    path.push(new THREE.Vector3(-8.6, 0, 5.6));
    chai = { mesh, path, i: 0, wait: 0, serving: null };
  }

  function roamTarget(entry) {
    const home = entry.mesh.userData.home || new THREE.Vector3();
    const room = entry.mesh.userData.room;
    const base = room ? room : { x: home.x, z: home.z };
    const angle = Math.random() * Math.PI * 2;
    const r = 0.8 + Math.random() * 1.9;
    return new THREE.Vector3(
      THREE.MathUtils.clamp(base.x + Math.cos(angle) * r, -9.4, 9.4),
      0,
      THREE.MathUtils.clamp(base.z + Math.sin(angle) * r * 0.7, -5.4, 5.4)
    );
  }

  function frame() {
    const dt = Math.min(clock.getDelta(), 0.05);
    const t = clock.elapsedTime;
    const now = performance.now();

    if (!chai && now > chaiAt) startChaiRound();

    charByAgent.forEach((entry) => {
      const m = entry.mesh;
      const u = m.userData;
      if (!u.next) {
        u.next = now + 6000 + Math.random() * 14000;
        u.mode = "work";
      }
      if (!u.target) u.target = u.home;

      // chai wallah served this desk: stand up, take cup, sit back
      if (u.servedAt && now - u.servedAt < 2200) {
        u.target = new THREE.Vector3(
          (u.home ? u.home.x : m.position.x) + 0.55,
          0,
          (u.home ? u.home.z : m.position.z) + 0.95
        );
      } else if (u.servedAt && now - u.servedAt >= 2200 && now - u.servedAt < 2400) {
        u.target = u.home;
      }

      if (u.mode === "work" && now > u.next && !u.servedAt) {
        u.mode = Math.random() < 0.75 ? "roam" : "stretch";
        u.target = u.mode === "roam" ? roamTarget(entry) : u.home;
        u.next = now + 4000 + Math.random() * 6000;
      }
      if (u.mode !== "work" && now > u.next) {
        u.mode = "work";
        u.target = u.home;
        u.next = now + 8000 + Math.random() * 16000;
      }

      const target = u.target;
      const d = target.distanceTo(m.position);
      if (d > 0.07) {
        const dir = target.clone().sub(m.position).normalize();
        m.position.addScaledVector(dir, Math.min(dt * 1.25, d));
        m.rotation.y = Math.atan2(dir.x, dir.z);
        m.position.y = Math.abs(Math.sin(t * 8 + u.phase)) * 0.045;
        u.armL.rotation.x = Math.sin(t * 8 + u.phase) * 0.55;
        u.armR.rotation.x = -Math.sin(t * 8 + u.phase) * 0.55;
        u.armL.rotation.z = 0.35;
        u.armR.rotation.z = -0.35;
        u.head.rotation.y = Math.sin(t * 2 + u.phase) * 0.15;
      } else {
        const home = u.home || m.position;
        m.rotation.y = Math.atan2(home.x - m.position.x || 0.0001, home.z - m.position.z || 0.0001) + Math.PI;
        if (Math.abs(m.position.x - home.x) < 0.2) m.rotation.y = Math.PI;
        m.position.y = Math.sin(t * 1.4 + u.phase) * 0.012;
        if (u.mode === "stretch") {
          // stands, one arm up, looks around, then back to work
          u.armL.rotation.x = -2.1 + Math.sin(t * 2) * 0.15;
          u.armR.rotation.x = -0.3;
          u.head.rotation.y = Math.sin(t * 1.5) * 0.5;
          u.head.rotation.x = 0;
        } else if (u.working) {
          u.armL.rotation.x = -0.95 + Math.sin(t * 11 + u.phase) * 0.4;
          u.armR.rotation.x = -0.95 - Math.sin(t * 11 + u.phase) * 0.4;
          u.head.rotation.x = 0.18 + Math.sin(t * 3 + u.phase) * 0.05;
          u.head.rotation.y = Math.sin(t * 0.8 + u.phase) * 0.1;
        } else {
          u.armL.rotation.x *= 0.92;
          u.armR.rotation.x *= 0.92;
          u.head.rotation.x = Math.sin(t * 1.1 + u.phase) * 0.05;
          u.head.rotation.y = Math.sin(t * 0.7 + u.phase) * 0.2;
        }
      }
      if (u.bubbleUntil && u.bubbleUntil < now) {
        u.bubble = null;
        u.bubbleUntil = 0;
      }
    });

    // chai wallah walks the round, pauses at each desk, then leaves
    if (chai) {
      const m = chai.mesh;
      if (chai.wait > 0) {
        chai.wait -= dt;
        m.position.y = Math.sin(t * 3) * 0.02;
        if (chai.serving) {
          const e = charByAgent.get(chai.serving);
          if (e) e.mesh.userData.servedAt = performance.now();
        }
      } else if (chai.i < chai.path.length) {
        const goal = chai.path[chai.i];
        const d = goal.distanceTo(m.position);
        if (d < 0.12) {
          chai.wait = 0.8;
          chai.serving = null;
          chai.i += 1;
        } else {
          const dir = goal.clone().sub(m.position).normalize();
          m.position.addScaledVector(dir, Math.min(dt * 0.95, d));
          m.rotation.y = Math.atan2(dir.x, dir.z);
          m.position.y = Math.abs(Math.sin(t * 7)) * 0.04;
        }
      } else {
        scene.remove(m);
        chai = null;
        chaiAt = performance.now() + CHAI_MS;
      }
    }

    renderer.render(scene, camera);
    requestAnimationFrame(frame);
  }
  frame();

  return {
    sync,
    resize,
    setActivity(deptId, text) {
      charByAgent.forEach((entry) => {
        if (entry.agent && entry.agent.department === deptId) {
          entry.mesh.userData.bubble = text;
          entry.mesh.userData.bubbleUntil = performance.now() + 7000;
        }
      });
    },
    anchorFor(agentId) {
      const entry = charByAgent.get(agentId);
      if (!entry) return null;
      const v = entry.mesh.position.clone();
      v.y += 1.9;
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

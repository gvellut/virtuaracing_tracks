import {
  Box3,
  Color,
  Mesh,
  PerspectiveCamera,
  Scene,
  Vector3,
  WebGLRenderer,
  type Group,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { loadCollisionOverlay, type CollisionOverlay } from "./collision";
import "./style.css";

const trackSelect = document.querySelector<HTMLFieldSetElement>("#track-select")!;
const trackName = document.querySelector<HTMLHeadingElement>("#track-name")!;
const viewport = document.querySelector<HTMLDivElement>("#viewport")!;
const canvas = document.querySelector<HTMLCanvasElement>("#track-canvas")!;
const status = document.querySelector<HTMLDivElement>("#status")!;
const startButton = document.querySelector<HTMLButtonElement>("#start-view")!;
const overheadButton = document.querySelector<HTMLButtonElement>("#overhead-view")!;
const collisionToggle = document.querySelector<HTMLInputElement>("#blocked-areas")!;

const WHEEL_TRAVEL_DISTANCE = 10;
// Match OrbitControls' conversions for pixel, line, and page wheel deltas.
const WHEEL_DELTA_PIXELS = [1, 16, 100];

const keyboardDirections = new Map([
  ["ArrowUp", new Vector3(0, 0, -1)],
  ["ArrowDown", new Vector3(0, 0, 1)],
  ["ArrowLeft", new Vector3(-1, 0, 0)],
  ["ArrowRight", new Vector3(1, 0, 0)],
  ["PageUp", new Vector3(0, 1, 0)],
  ["PageDown", new Vector3(0, -1, 0)],
]);

function disposeTrack(track: Group) {
  track.traverse((object) => {
    if (object instanceof Mesh) {
      object.geometry.dispose();
      const materials = Array.isArray(object.material) ? object.material : [object.material];
      for (const material of materials) material.dispose();
    }
  });
}

function initializeViewer() {
  const renderer = new WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

  const scene = new Scene();
  const sky = new Color("#8eaee7");
  const backdrop = new Color("#28374a");
  scene.background = sky;

  const camera = new PerspectiveCamera(48, 1, 0.4, 10_000);
  const controls = new OrbitControls(camera, canvas);
  controls.cursorStyle = "grab";
  controls.minDistance = 1;
  controls.maxDistance = 8_000;
  controls.addEventListener("change", render);

  const loader = new GLTFLoader();
  const bounds = new Box3();
  const cameraOffset = new Vector3();
  let track: Group | undefined;
  let startCamera: PerspectiveCamera | undefined;
  let collision: CollisionOverlay | undefined;
  let showBlockedAreas = false;
  let request: AbortController | undefined;
  let overhead = false;

  function render() {
    if (track) renderer.render(scene, camera);
  }

  function resize() {
    const { clientWidth: width, clientHeight: height } = viewport;
    if (!width || !height) return;

    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    if (overhead) resetOverhead();
    else render();
  }

  function resetStart() {
    if (!startCamera) return;
    overhead = false;
    scene.background = sky;
    camera.fov = startCamera.fov;
    camera.updateProjectionMatrix();
    startCamera.getWorldPosition(camera.position);
    startCamera.getWorldDirection(controls.target)
      .setY(0)
      .normalize()
      .multiplyScalar(24)
      .add(camera.position);
    controls.update();
    render();
  }

  function resetOverhead() {
    if (!track) return;
    overhead = true;
    scene.background = backdrop;
    camera.fov = 48;
    camera.updateProjectionMatrix();

    const size = bounds.getSize(new Vector3());
    const halfFov = camera.fov * Math.PI / 360;
    const fit = 0.56 * Math.max(size.z, size.x / camera.aspect) / Math.tan(halfFov);
    bounds.getCenter(controls.target);
    camera.position.copy(controls.target);
    camera.position.y += size.y / 2 + fit;
    // A small Z offset gives OrbitControls a defined heading at the pole.
    camera.position.z += 0.001;
    controls.update();
    render();
  }

  async function loadTrack(input: HTMLInputElement) {
    request?.abort();
    const current = new AbortController();
    request = current;

    trackName.textContent = input.labels?.[0]?.textContent?.trim() ?? input.value;
    status.hidden = false;
    status.textContent = "Loading circuit…";
    startButton.disabled = true;
    overheadButton.disabled = true;
    collisionToggle.disabled = true;
    collisionToggle.checked = false;
    controls.enabled = false;
    collision?.dispose();
    collision = undefined;
    if (track) {
      scene.remove(track);
      disposeTrack(track);
      track = undefined;
    }

    try {
      const url = `${import.meta.env.BASE_URL}tracks/${input.value}.glb`;
      const response = await fetch(url, { signal: current.signal });
      if (!response.ok) throw new Error(`HTTP ${response.status} for ${url}`);
      const data = await response.arrayBuffer();
      if (current.signal.aborted) return;
      const gltf = await loader.parseAsync(data, "");
      if (current.signal.aborted) {
        disposeTrack(gltf.scene);
        return;
      }

      const raceCamera = gltf.cameras[0];
      if (!(raceCamera instanceof PerspectiveCamera)) {
        disposeTrack(gltf.scene);
        throw new Error("Missing race start camera");
      }
      const overlay = await loadCollisionOverlay(gltf, renderer.capabilities.maxTextureSize)
        .catch((error: unknown) => {
          if (!current.signal.aborted) console.warn("Could not load the collision overlay", error);
          return undefined;
        });
      if (current.signal.aborted) {
        overlay?.dispose();
        disposeTrack(gltf.scene);
        return;
      }
      startCamera = raceCamera;
      collision = overlay;
      if (collision) {
        collisionToggle.checked = showBlockedAreas;
        collisionToggle.disabled = false;
        collision.setVisible(showBlockedAreas);
      }
      track = gltf.scene;
      scene.add(track);
      bounds.setFromObject(track, true);
      status.hidden = true;
      startButton.disabled = false;
      overheadButton.disabled = false;
      controls.enabled = true;
      resetStart();
    } catch (error) {
      if (current.signal.aborted) return;
      console.error("Could not load circuit", error);
      status.textContent = "Could not load the circuit. Generate the GLB files in website/public/tracks and reload.";
    }
  }

  canvas.addEventListener("pointerdown", () => canvas.focus({ preventScroll: true }));
  controls.addEventListener("start", () => { overhead = false; });
  canvas.addEventListener("wheel", (event) => {
    if (!controls.enabled || !controls.enableZoom || event.buttons !== 0 || event.ctrlKey) return;

    const deltaScale = WHEEL_DELTA_PIXELS[event.deltaMode] ?? 1;
    const delta = event.deltaY * deltaScale;
    if (delta >= 0) return;

    const distance = controls.getDistance();
    const closeDistance = Math.max(0, distance - WHEEL_TRAVEL_DISTANCE);
    // Use the same exponential dolly as OrbitControls up to the handoff.
    const zoom = Math.log(0.95) * controls.zoomSpeed * delta / 100;
    const zoomToThreshold = Math.log1p(closeDistance / WHEEL_TRAVEL_DISTANCE);
    if (zoom <= zoomToThreshold) return;

    // Consume the crossing event before OrbitControls applies its own dolly.
    event.preventDefault();
    event.stopImmediatePropagation();
    overhead = false;
    const travel = (zoom - zoomToThreshold) * WHEEL_TRAVEL_DISTANCE;
    cameraOffset.subVectors(controls.target, camera.position).divideScalar(distance);
    camera.position.addScaledVector(cameraOffset, closeDistance + travel);
    controls.target.addScaledVector(cameraOffset, travel);
    controls.update();
  }, { capture: true, passive: false });
  canvas.addEventListener("keydown", (event) => {
    const direction = keyboardDirections.get(event.key);
    if (!direction || !controls.enabled || event.altKey || event.ctrlKey || event.metaKey) return;

    event.preventDefault();
    overhead = false;
    cameraOffset.copy(direction).applyQuaternion(camera.quaternion)
      .multiplyScalar(controls.getDistance() * 0.04);
    // Move the orbit target with the camera to preserve the viewing angle and distance.
    camera.position.add(cameraOffset);
    controls.target.add(cameraOffset);
    controls.update();
  });
  startButton.addEventListener("click", resetStart);
  overheadButton.addEventListener("click", resetOverhead);
  collisionToggle.addEventListener("change", () => {
    showBlockedAreas = collisionToggle.checked;
    collision?.setVisible(showBlockedAreas);
    render();
  });
  trackSelect.addEventListener("change", (event) => {
    if (event.target instanceof HTMLInputElement) void loadTrack(event.target);
  });

  new ResizeObserver(resize).observe(viewport);
  resize();
  void loadTrack(trackSelect.querySelector<HTMLInputElement>("input:checked")!);
}

try {
  initializeViewer();
} catch (error) {
  console.error("Could not start the viewer", error);
  status.textContent = "The viewer needs WebGL 2. Enable hardware acceleration and reload.";
}

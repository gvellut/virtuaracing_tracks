import {
  Box3,
  Color,
  Mesh,
  PerspectiveCamera,
  Quaternion,
  Raycaster,
  Scene,
  Vector2,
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
const WHEEL_FOCUS_PAUSE_MS = 250;
// Match OrbitControls' conversions for pixel, line, and page wheel deltas.
const WHEEL_DELTA_PIXELS = [1, 16, 100];

const KEYBOARD_TURN_RATE = 150 * Math.PI / 180;
const KEYBOARD_MOVE_RATE = 1.2;
const KEYBOARD_FAST_MOVE_MULTIPLIER = 2;
const KEYBOARD_TAP_SECONDS = 1 / 60;
const KEYBOARD_MAX_FRAME_SECONDS = 0.05;

type WheelFocus = {
  x: number;
  y: number;
  lastEvent: number;
  direction: Vector3;
  distance: number;
};

const keyboardDirections = new Map([
  ["ArrowUp", new Vector3(0, 0, -1)],
  ["ArrowDown", new Vector3(0, 0, 1)],
  ["ArrowLeft", new Vector3(-1, 0, 0)],
  ["ArrowRight", new Vector3(1, 0, 0)],
  ["PageUp", new Vector3(0, 1, 0)],
  ["PageDown", new Vector3(0, -1, 0)],
]);

function zoomedDistance(distance: number, amount: number) {
  const offset = distance / WHEEL_TRAVEL_DISTANCE - 1;
  // The logarithmic and linear portions meet at the same speed.
  const next = (offset > 0 ? Math.log1p(offset) : offset) - amount;
  return WHEEL_TRAVEL_DISTANCE * (next > 0 ? Math.exp(next) : 1 + next);
}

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
  const defaultPanSpeed = controls.panSpeed;

  const loader = new GLTFLoader();
  const bounds = new Box3();
  const cameraOffset = new Vector3();
  const raycaster = new Raycaster();
  const pointer = new Vector2();
  const dragOrientation = new Quaternion();
  const dragRotation = new Quaternion();
  const heldKeys = new Map<string, Vector3>();
  const keyboardMovement = new Vector3();
  let keyboardFrame: number | undefined;
  let lastKeyboardFrame = 0;
  let shiftHeld = false;
  let dragPivot: Vector3 | undefined;
  let wheelFocus: WheelFocus | undefined;
  let interacting = false;
  let track: Group | undefined;
  let startCamera: PerspectiveCamera | undefined;
  let collision: CollisionOverlay | undefined;
  let showBlockedAreas = false;
  let request: AbortController | undefined;
  let overhead = false;

  function render() {
    if (track) renderer.render(scene, camera);
  }

  function pickTrackPoint(clientX: number, clientY: number) {
    if (!track) return;
    const { left, top, width, height } = canvas.getBoundingClientRect();
    if (!width || !height) return;

    pointer.set(2 * (clientX - left) / width - 1, 1 - 2 * (clientY - top) / height);
    camera.updateMatrixWorld();
    raycaster.setFromCamera(pointer, camera);
    // Convert the camera's clip depths to distances along this ray.
    const depthScale = raycaster.ray.direction.dot(camera.getWorldDirection(cameraOffset));
    raycaster.near = camera.near / depthScale;
    raycaster.far = camera.far / depthScale;
    return raycaster.intersectObject(track)[0];
  }

  function clearDragAnchor() {
    dragPivot = undefined;
    controls.panSpeed = defaultPanSpeed;
  }

  function resize() {
    const { clientWidth: width, clientHeight: height } = viewport;
    if (!width || !height) return;

    wheelFocus = undefined;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    if (overhead) resetOverhead();
    else render();
  }

  function resetStart() {
    if (!startCamera) return;
    clearDragAnchor();
    wheelFocus = undefined;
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
    clearDragAnchor();
    wheelFocus = undefined;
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

  function stopKeyboardNavigation() {
    heldKeys.clear();
    if (keyboardFrame !== undefined) cancelAnimationFrame(keyboardFrame);
    keyboardFrame = undefined;
  }

  function moveWithKeyboard(seconds: number) {
    keyboardMovement.set(0, 0, 0);
    // An arrow key and its numpad equivalent can both map to the same direction.
    for (const direction of new Set(heldKeys.values())) keyboardMovement.add(direction);
    const angle = shiftHeld ? 0 : -keyboardMovement.x * KEYBOARD_TURN_RATE * seconds;
    if (!shiftHeld) keyboardMovement.x = 0;
    if (angle === 0 && keyboardMovement.lengthSq() === 0) return;

    overhead = false;
    wheelFocus = undefined;
    keyboardMovement.clampLength(0, 1);
    if (shiftHeld) {
      keyboardMovement.y *= KEYBOARD_FAST_MOVE_MULTIPLIER;
      keyboardMovement.z *= KEYBOARD_FAST_MOVE_MULTIPLIER;
    }
    keyboardMovement.applyQuaternion(camera.quaternion);
    if (angle !== 0) {
      // Swing the orbit target around the camera to turn in place at the current pitch.
      cameraOffset.subVectors(controls.target, camera.position).applyAxisAngle(camera.up, angle);
      controls.target.copy(camera.position).add(cameraOffset);
      // Use the midpoint heading when a turn and a translation share a frame.
      keyboardMovement.applyAxisAngle(camera.up, angle / 2);
      if (dragPivot) {
        // Keep the active drag from applying the keyboard turn around the picked point.
        dragOrientation.premultiply(dragRotation.setFromAxisAngle(camera.up, angle));
      }
    }

    keyboardMovement.multiplyScalar(controls.getDistance() * KEYBOARD_MOVE_RATE * seconds);
    // Move the orbit target with the camera to preserve the viewing angle and distance.
    camera.position.add(keyboardMovement);
    controls.target.add(keyboardMovement);
    controls.update();
  }

  function animateKeyboard(now: number) {
    // Limit the step after a stalled frame so the camera cannot jump far ahead.
    const seconds = Math.min((now - lastKeyboardFrame) / 1000, KEYBOARD_MAX_FRAME_SECONDS);
    lastKeyboardFrame = now;
    keyboardFrame = requestAnimationFrame(animateKeyboard);
    if (seconds > 0) moveWithKeyboard(seconds);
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
    stopKeyboardNavigation();
    clearDragAnchor();
    wheelFocus = undefined;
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

  canvas.addEventListener("pointerdown", (event) => {
    canvas.focus({ preventScroll: true });
    if (!controls.enabled || !event.isPrimary || event.pointerType === "touch"
      || event.ctrlKey || event.metaKey || event.shiftKey) return;

    if (event.button === 2 && controls.enablePan) {
      const hit = pickTrackPoint(event.clientX, event.clientY);
      // OrbitControls scales pan by target distance. Use the grabbed point's forward depth instead.
      controls.panSpeed = hit
        ? -cameraOffset.copy(hit.point).applyMatrix4(camera.matrixWorldInverse).z / controls.getDistance()
        : defaultPanSpeed;
    } else if (event.button === 0 && controls.enableRotate) {
      dragPivot = pickTrackPoint(event.clientX, event.clientY)?.point;
      dragOrientation.copy(camera.quaternion);
    }
  });
  controls.addEventListener("change", () => {
    if (dragPivot) {
      // Shift the built-in orbit from the view center to the picked track point.
      dragRotation.copy(dragOrientation).invert().premultiply(camera.quaternion);
      cameraOffset.subVectors(controls.target, dragPivot).applyQuaternion(dragRotation)
        .add(dragPivot).sub(controls.target);
      camera.position.add(cameraOffset);
      controls.target.add(cameraOffset);
      dragOrientation.copy(camera.quaternion);
    }
    render();
  });
  controls.addEventListener("start", () => {
    overhead = false;
    interacting = true;
    wheelFocus = undefined;
  });
  controls.addEventListener("end", () => {
    interacting = false;
    clearDragAnchor();
  });
  canvas.addEventListener("wheel", (event) => {
    if (!controls.enabled || !controls.enableZoom || interacting || event.ctrlKey) return;

    const deltaScale = WHEEL_DELTA_PIXELS[event.deltaMode] ?? 1;
    const delta = event.deltaY * deltaScale;
    if (delta === 0) return;

    // Keep the ray through a continuous scroll, even after passing the picked surface.
    if (wheelFocus && (wheelFocus.x !== event.clientX || wheelFocus.y !== event.clientY)) {
      wheelFocus = undefined;
    }
    if (!wheelFocus || event.timeStamp - wheelFocus.lastEvent > WHEEL_FOCUS_PAUSE_MS) {
      const hit = pickTrackPoint(event.clientX, event.clientY);
      if (hit) {
        wheelFocus = {
          x: event.clientX,
          y: event.clientY,
          lastEvent: event.timeStamp,
          direction: raycaster.ray.direction.clone(),
          distance: hit.distance,
        };
      }
    }
    if (!wheelFocus && delta > 0) return;

    const distance = controls.getDistance();
    const zoom = Math.log(0.95) * controls.zoomSpeed * delta / 100;
    const focusDistance = wheelFocus?.distance ?? distance;
    const scaleDistance = Math.max(focusDistance, WHEEL_TRAVEL_DISTANCE);
    const nextFocusDistance = Math.min(
      zoomedDistance(focusDistance, zoom),
      scaleDistance * controls.maxDistance / distance,
    );
    // Scale the view target with the zoom and keep its gap steady during linear travel.
    const nextDistance = Math.max(
      Math.min(distance, WHEEL_TRAVEL_DISTANCE),
      distance * Math.max(nextFocusDistance, WHEEL_TRAVEL_DISTANCE) / scaleDistance,
    );

    // Consume the event before OrbitControls applies its own dolly.
    event.preventDefault();
    event.stopImmediatePropagation();
    overhead = false;
    camera.getWorldDirection(cameraOffset);
    camera.position.addScaledVector(wheelFocus?.direction ?? cameraOffset, focusDistance - nextFocusDistance);
    // Keep looking in the same direction while the camera moves along the cursor ray.
    controls.target.copy(camera.position).addScaledVector(cameraOffset, nextDistance);
    if (wheelFocus) {
      wheelFocus.distance = nextFocusDistance;
      wheelFocus.lastEvent = event.timeStamp;
    }
    controls.update();
  }, { capture: true, passive: false });
  canvas.addEventListener("keydown", (event) => {
    shiftHeld = event.shiftKey;
    if (event.altKey || event.ctrlKey || event.metaKey) {
      stopKeyboardNavigation();
      return;
    }

    const direction = keyboardDirections.get(event.key);
    if (!direction || !controls.enabled) return;

    event.preventDefault();
    if (event.repeat) return;
    // Match the release to the physical key even if its reported value changes.
    const key = event.code || event.key;
    const staleDirection = heldKeys.get(key);
    if (staleDirection) {
      // A fresh press means the earlier release was missed. Clear that axis before restarting it.
      for (const [heldKey, heldDirection] of heldKeys) {
        if (staleDirection.dot(heldDirection) !== 0) heldKeys.delete(heldKey);
      }
    }
    heldKeys.set(key, direction);
    if (keyboardFrame !== undefined) return;

    // Give a quick tap a step even when it ends before the next frame.
    moveWithKeyboard(KEYBOARD_TAP_SECONDS);
    lastKeyboardFrame = performance.now();
    keyboardFrame = requestAnimationFrame(animateKeyboard);
  });
  // Capture releases even when they are delivered to an element other than the canvas.
  window.addEventListener("keyup", (event) => {
    shiftHeld = event.shiftKey;
    if (heldKeys.delete(event.code || event.key) && heldKeys.size === 0) {
      stopKeyboardNavigation();
    }
  }, { capture: true });
  canvas.addEventListener("blur", stopKeyboardNavigation);
  window.addEventListener("blur", stopKeyboardNavigation);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopKeyboardNavigation();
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

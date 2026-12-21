/*
 * Dobry_Master Photo Render
 * Дополнительный статичный фоторежим на three-gpu-pathtracer.
 *
 * Основной редактор остаётся на Three.js r128. Для фоторежима сцена
 * сериализуется и восстанавливается в отдельной версии Three.js r187.
 * Никакие объекты основной сцены не мутируются.
 */
import * as THREE from 'three/webgpu';
import { WebGPUPathTracer } from 'three-gpu-pathtracer/webgpu';

let activeRenderer = null;
let activeTracer = null;
let activeOverlay = null;
let activeFrame = 0;
let activeBridge = null;
let isStarting = false;

function setStatus(text) {
    const node = activeOverlay && activeOverlay.querySelector('[data-dm-photo-status]');
    if (node) node.textContent = text;
}

function makeOverlay(host) {
    const overlay = document.createElement('div');
    overlay.id = 'dm-photo-render-overlay';
    overlay.style.cssText = [
        'position:absolute', 'inset:0', 'z-index:9999', 'display:flex',
        'flex-direction:column', 'background:#10141b', 'color:#fff',
        'font-family:Arial,sans-serif', 'overflow:hidden'
    ].join(';');

    const bar = document.createElement('div');
    bar.style.cssText = 'display:flex;align-items:center;gap:8px;padding:9px 10px;background:#171e29;flex:0 0 auto;';
    bar.innerHTML = `
      <div style="flex:1;min-width:0">
        <div style="font-size:13px;font-weight:700">Фоторендер потолка</div>
        <div data-dm-photo-status style="font-size:11px;color:#bac6d6;margin-top:3px">Подготовка сцены…</div>
      </div>
      <button type="button" data-dm-photo-save style="border:0;border-radius:8px;padding:8px 10px;background:#2474c8;color:#fff;font-weight:700">Сохранить</button>
      <button type="button" data-dm-photo-close style="border:0;border-radius:8px;padding:8px 10px;background:#3b4655;color:#fff;font-weight:700">Назад</button>
    `;

    const canvasWrap = document.createElement('div');
    canvasWrap.style.cssText = 'position:relative;flex:1;min-height:0;overflow:hidden;background:#0b0e13;';
    const canvas = document.createElement('canvas');
    canvas.style.cssText = 'display:block;width:100%;height:100%;';
    canvasWrap.appendChild(canvas);

    const foot = document.createElement('div');
    foot.style.cssText = 'padding:7px 10px;background:#171e29;color:#aeb9c8;font-size:10px;line-height:1.35;flex:0 0 auto;';
    foot.textContent = 'Качество накапливается постепенно. Пока идёт расчёт, не закрывайте окно. На слабых видеокартах рендер может занять несколько минут.';

    overlay.append(bar, canvasWrap, foot);
    host.appendChild(overlay);

    bar.querySelector('[data-dm-photo-close]').addEventListener('click', () => stopDobryPhotoRender(true));
    bar.querySelector('[data-dm-photo-save]').addEventListener('click', () => savePhoto(canvas));
    return { overlay, canvas, status: bar.querySelector('[data-dm-photo-status]') };
}

function savePhoto(canvas) {
    try {
        const a = document.createElement('a');
        a.download = 'Dobry_Master_fotorender.png';
        a.href = canvas.toDataURL('image/png');
        document.body.appendChild(a);
        a.click();
        a.remove();
    } catch (e) {
        alert('Не удалось сохранить изображение: ' + (e && e.message ? e.message : e));
    }
}

function copyCamera(source) {
    const camera = new THREE.PerspectiveCamera(
        source.fov || 60,
        source.aspect || 1,
        source.near || 0.08,
        source.far || 80
    );
    camera.zoom = source.zoom || 1;
    camera.up.set(source.up.x, source.up.y, source.up.z);
    camera.position.set(source.position.x, source.position.y, source.position.z);
    camera.quaternion.set(
        source.quaternion.x, source.quaternion.y,
        source.quaternion.z, source.quaternion.w
    );
    camera.scale.set(source.scale.x, source.scale.y, source.scale.z);
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld(true);
    return camera;
}

function convertMaterial(material) {
    if (!material) return new THREE.MeshStandardMaterial({ color: 0xb9b9b9, roughness: 0.85 });
    if (material.isMeshStandardMaterial || material.isMeshPhysicalMaterial) {
        material.needsUpdate = true;
        return material;
    }

    const basic = !!material.isMeshBasicMaterial;
    const color = material.color ? material.color.clone() : new THREE.Color(0xb9b9b9);
    const shininess = Number(material.shininess) || 25;
    const roughness = material.roughness != null
        ? material.roughness
        : Math.max(0.08, Math.min(1, Math.sqrt(2 / (shininess + 2))));

    const out = new THREE.MeshStandardMaterial({
        color: basic ? 0x111111 : color,
        map: material.map || null,
        normalMap: material.normalMap || null,
        roughnessMap: material.roughnessMap || null,
        metalnessMap: material.metalnessMap || null,
        aoMap: material.aoMap || null,
        bumpMap: material.bumpMap || null,
        bumpScale: material.bumpScale != null ? material.bumpScale : 0.025,
        emissiveMap: material.emissiveMap || null,
        emissive: basic ? color : (material.emissive || new THREE.Color(0x000000)),
        emissiveIntensity: basic ? 0.55 : (material.emissiveIntensity != null ? material.emissiveIntensity : 1),
        roughness,
        metalness: material.metalness != null ? material.metalness : (material.specular ? 0.04 : 0.0),
        transparent: !!material.transparent,
        opacity: material.opacity != null ? material.opacity : 1,
        alphaMap: material.alphaMap || null,
        alphaTest: material.alphaTest || 0,
        side: material.side != null ? material.side : THREE.FrontSide,
        depthWrite: material.depthWrite !== false
    });

    if (material.name) out.name = material.name;
    return out;
}

function upgradeSceneMaterialsAndLights(scene) {
    scene.traverse((object) => {
        if (object.isMesh && object.material) {
            if (Array.isArray(object.material)) {
                object.material = object.material.map(convertMaterial);
            } else {
                object.material = convertMaterial(object.material);
            }
            // Путь трассировки требует корректных нормалей и тангентов.
            if (object.geometry && object.geometry.isBufferGeometry) {
                if (!object.geometry.attributes.normal) object.geometry.computeVertexNormals();
            }
        }

        // Старые интенсивности сцены рассчитаны под Three.js r128.
        // Переводим их в более подходящий диапазон физических единиц новой версии.
        if (object.isPointLight || object.isSpotLight) {
            object.intensity = Math.max(0.01, object.intensity * 28);
            if (object.isSpotLight) object.radius = 0.035;
        } else if (object.isHemisphereLight) {
            object.intensity = Math.max(0.35, object.intensity * 1.8);
        } else if (object.isAmbientLight) {
            object.intensity = Math.max(0.2, object.intensity * 1.7);
        } else if (object.isDirectionalLight) {
            object.intensity = Math.max(0.5, object.intensity * 1.5);
        }
    });
    scene.updateMatrixWorld(true);
}

async function waitForTextureImages(scene, timeoutMs = 7000) {
    const pending = [];
    const seen = new Set();

    scene.traverse((object) => {
        const mats = object.material ? (Array.isArray(object.material) ? object.material : [object.material]) : [];
        mats.forEach((mat) => {
            if (!mat) return;
            ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'emissiveMap', 'aoMap', 'bumpMap', 'alphaMap'].forEach((key) => {
                const tex = mat[key];
                const img = tex && tex.image;
                if (!img || seen.has(img)) return;
                seen.add(img);
                if (typeof img.complete === 'boolean' && !img.complete) {
                    pending.push(new Promise((resolve) => {
                        const done = () => resolve();
                        img.addEventListener('load', done, { once: true });
                        img.addEventListener('error', done, { once: true });
                    }));
                }
            });
        });
    });

    if (pending.length) {
        await Promise.race([
            Promise.all(pending),
            new Promise((resolve) => setTimeout(resolve, timeoutMs))
        ]);
    }
}

async function buildPhotoScene(sourceScene, sourceCamera) {
    sourceScene.updateMatrixWorld(true);
    const json = sourceScene.toJSON();
    const loader = new THREE.ObjectLoader();
    const scene = loader.parse(json);
    const camera = copyCamera(sourceCamera);
    upgradeSceneMaterialsAndLights(scene);
    await waitForTextureImages(scene);
    return { scene, camera };
}

async function startDobryPhotoRender() {
    if (isStarting || activeOverlay) return;
    const bridge = window.DMPhotoBridge;
    if (!bridge || !bridge.getScene || !bridge.getCamera || !bridge.getHost) {
        alert('Сначала откройте обычное 3D-превью комнаты.');
        return;
    }
    if (!navigator.gpu) {
        alert('На этом устройстве WebGPU недоступен. Обычный 3D-режим продолжит работать как раньше. Попробуйте обновлённый Chrome или Edge с актуальным драйвером видеокарты.');
        return;
    }

    isStarting = true;
    activeBridge = bridge;
    const host = bridge.getHost();
    const ui = makeOverlay(host);
    activeOverlay = ui.overlay;
    bridge.pause();

    try {
        setStatus('Копирование геометрии и материалов…');
        const { scene, camera } = await buildPhotoScene(bridge.getScene(), bridge.getCamera());

        const rect = ui.canvas.getBoundingClientRect();
        const width = Math.max(480, Math.min(1600, Math.round(rect.width || host.clientWidth || 900)));
        const height = Math.max(320, Math.min(1200, Math.round(rect.height || host.clientHeight || 600)));

        activeRenderer = new THREE.WebGPURenderer({
            canvas: ui.canvas,
            antialias: false,
            alpha: false,
            powerPreference: 'high-performance',
            preserveDrawingBuffer: true
        });
        activeRenderer.setPixelRatio(1);
        activeRenderer.setSize(width, height, false);
        activeRenderer.toneMapping = THREE.ACESFilmicToneMapping;
        activeRenderer.toneMappingExposure = 1.15;
        activeRenderer.outputColorSpace = THREE.SRGBColorSpace;
        await activeRenderer.init();

        setStatus('Построение ускоряющих структур…');
        activeTracer = new WebGPUPathTracer(activeRenderer);
        activeTracer.maxBounces = 5;
        activeTracer.maxSamples = 160;
        activeTracer.frameBudget = 50000;
        activeTracer.targetFrameTime = 28;
        activeTracer.adaptiveFrameBudget = true;
        activeTracer.renderScale = 0.72;
        activeTracer.dynamicLowRes = true;
        await activeTracer.setScene(scene, camera);
        setStatus('Сцена готова. Накапливаем реалистичное освещение…');

        const renderLoop = () => {
            if (!activeTracer || !activeRenderer || !activeOverlay) return;
            try {
                activeTracer.renderSample();
                const stage = activeTracer.compiling ? 'Компиляция шейдеров…' :
                    (activeTracer.complete ? 'Готово · качество достигнуто' : 'Фоторендер · идёт расчёт света');
                setStatus(stage);
            } catch (e) {
                console.error('[Dobry_Master PhotoRender] renderSample', e);
                setStatus('Ошибка рендера: ' + (e && e.message ? e.message : e));
                return;
            }
            activeFrame = requestAnimationFrame(renderLoop);
        };
        renderLoop();
    } catch (e) {
        console.error('[Dobry_Master PhotoRender] init', e);
        setStatus('Не удалось запустить фоторендер: ' + (e && e.message ? e.message : e));
        const retryNote = document.createElement('div');
        retryNote.style.cssText = 'padding:10px;color:#ffd2d2;font-size:12px;';
        retryNote.textContent = 'Обычная 3D-сцена не изменена. Нажмите «Назад», чтобы вернуться.';
        activeOverlay.appendChild(retryNote);
    } finally {
        isStarting = false;
    }
}

function stopDobryPhotoRender(resumeMain = true) {
    if (activeFrame) {
        cancelAnimationFrame(activeFrame);
        activeFrame = 0;
    }
    try { if (activeTracer) activeTracer.dispose(); } catch (e) {}
    try { if (activeRenderer) activeRenderer.dispose(); } catch (e) {}
    activeTracer = null;
    activeRenderer = null;
    if (activeOverlay && activeOverlay.parentNode) activeOverlay.parentNode.removeChild(activeOverlay);
    activeOverlay = null;

    const bridge = activeBridge;
    activeBridge = null;
    window.DMPhotoModeActive = false;
    if (resumeMain && bridge && bridge.resume) {
        try { bridge.resume(); } catch (e) {}
    }
}

window.startDobryPhotoRender = startDobryPhotoRender;
window.stopDobryPhotoRender = stopDobryPhotoRender;

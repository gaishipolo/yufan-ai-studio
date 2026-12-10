import { useEffect, useRef } from 'react';
import * as THREE from 'three';

const PHOTO_SILK_VERTEX = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = vec4(position.xy, 0.0, 1.0);
  }
`;

const PHOTO_SILK_FRAGMENT = /* glsl */ `
  uniform sampler2D uMap;
  uniform float uTime;
  uniform vec2 uMouse;
  uniform vec2 uResolution;
  uniform vec2 uImageSize;
  uniform float uDark;

  varying vec2 vUv;

  // 等比 cover 映射，保证任何屏幕比例下实拍真丝都不拉伸变形
  vec2 coverUv(vec2 uv, vec2 res, vec2 imgSize) {
    float screenRatio = res.x / max(1.0, res.y);
    float imgRatio = imgSize.x / max(1.0, imgSize.y);
    vec2 scale = vec2(1.0);
    if (screenRatio > imgRatio) {
      scale.y = imgRatio / screenRatio;
    } else {
      scale.x = screenRatio / imgRatio;
    }
    return (uv - 0.5) * scale + 0.5;
  }

  void main() {
    // 1. 极微弱的镜头呼吸缩放 + 鼠标景深视差（留 3% 边缘余量防穿帮）
    float breath = 1.045 + sin(uTime * 0.28) * 0.012;
    vec2 centered = (vUv - 0.5) / breath + 0.5;
    vec2 parallax = uMouse * vec2(-0.012, 0.008);
    vec2 baseUv = coverUv(centered + parallax, uResolution, uImageSize);

    vec3 raw = texture2D(uMap, clamp(baseUv, 0.002, 0.998)).rgb;

    // 2. 智能识别真实香槟金真丝区域：只让丝绸随风飘动，背后的古典建筑立柱保持沉稳不扭曲
    float lum = dot(raw, vec3(0.299, 0.587, 0.114));
    float warmth = clamp((raw.r - raw.b) * 3.1, 0.0, 1.0);
    float silkMask = smoothstep(0.14, 0.40, lum) * smoothstep(0.16, 0.52, warmth);
    // 右上角窗户光柱保持稳定，聚焦中下与中央大面积飘动的真丝主体
    float windowDamp = 1.0 - smoothstep(0.76, 0.98, baseUv.x) * smoothstep(0.76, 0.98, baseUv.y) * 0.72;
    silkMask *= windowDamp;

    // 3. 多频顺滑风场波浪位移（沿丝绸走势左下 -> 右上自然起伏）
    float flow1 = baseUv.x * 5.4 - baseUv.y * 2.2 - uTime * 1.05;
    float flow2 = baseUv.x * 9.8 + baseUv.y * 3.2 - uTime * 1.55;
    float flow3 = baseUv.x * 3.0 - baseUv.y * 4.4 - uTime * 0.68;

    vec2 windShift = vec2(
      sin(flow1) * 0.0095 + sin(flow2) * 0.0036,
      cos(flow1 * 0.9 + 0.65) * 0.0165 + sin(flow3) * 0.0062
    );

    // 鼠标经过丝绸时产生柔和的局部轻拂波纹
    vec2 mouseUv = uMouse * 0.5 + 0.5;
    float mDist = length(baseUv - mouseUv);
    vec2 breezeShift = vec2(
      sin(mDist * 14.0 - uTime * 2.4),
      cos(mDist * 12.0 - uTime * 2.1)
    ) * exp(-mDist * 4.2) * 0.0085;

    vec2 flowedUv = clamp(baseUv + (windShift + breezeShift) * silkMask, 0.002, 0.998);
    vec3 col = texture2D(uMap, flowedUv).rgb;

    // 4. 随风起伏的丝绸高光流转与折谷明暗呼吸（强化真实 3D 绸缎立体流动感）
    float crest = sin(flow1 + 0.45) * 0.5 + 0.5;
    float highlight = pow(crest, 2.3) * smoothstep(0.28, 0.76, lum) * silkMask;
    float shadowFold = (1.0 - crest) * silkMask;

    col += vec3(0.18, 0.13, 0.065) * highlight;
    col *= 1.0 - shadowFold * 0.13;

    // 5. 柔和空气光尘（圆形光斑随风轻漂，不出现硬方块）
    float dustField = 0.0;
    for (int i = 0; i < 18; i++) {
      float fi = float(i);
      vec2 seed = vec2(
        fract(sin(fi * 127.1 + 31.7) * 43758.5453),
        fract(sin(fi * 269.5 + 18.3) * 43758.5453)
      );
      vec2 pos = vec2(
        fract(seed.x + uTime * (0.008 + fract(fi * 0.37) * 0.010)),
        fract(seed.y + sin(uTime * 0.4 + fi) * 0.035 + uTime * 0.004)
      );
      vec2 delta = (vUv - pos) * vec2(uResolution.x / max(1.0, uResolution.y), 1.0);
      float r = 0.003 + fract(fi * 0.61) * 0.005;
      float d = length(delta);
      float twinkle = 0.45 + 0.55 * sin(uTime * 1.4 + fi * 2.3);
      dustField += smoothstep(r, 0.0, d) * twinkle;
    }
    col += vec3(1.0, 0.91, 0.72) * dustField * 0.32;

    // 6. 昼夜双主题调色融合：黑夜保持浓郁奢华暗金大片，白天柔和提亮成日光香槟画廊
    vec3 dayTint = mix(col * 1.08 + vec3(0.10, 0.08, 0.05), vec3(0.94, 0.91, 0.86), 0.34);
    vec3 finalCol = mix(dayTint, col, uDark);

    gl_FragColor = vec4(finalCol, 1.0);
  }
`;

export interface SilkClothCanvasProps {
  theme: 'light' | 'dark';
}

/**
 * 实拍真丝纹理 + WebGL 织物遮罩风场飘动引擎（登录页高奢动态背景）。
 * - 100% 保留实拍香槟真丝与古典光柱的真实摄影质感；
 * - 仅对丝绸区域施加 60fps 顺滑风场波浪位移、丝缎高光流转与鼠标轻拂波纹，建筑立柱保持沉稳；
 * - 无 WebGL 或 jsdom 环境下平滑降级为静态实拍大图。
 */
export function SilkClothCanvas({ theme }: SilkClothCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const themeRef = useRef(theme);
  themeRef.current = theme;

  useEffect(() => {
    const container = containerRef.current;
    if (!container || typeof window === 'undefined') return undefined;
    if (navigator.userAgent.includes('jsdom')) return undefined;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: false,
        powerPreference: 'high-performance',
      });
    } catch {
      return undefined;
    }

    const reducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const width = container.clientWidth || window.innerWidth;
    const height = Math.max(1, container.clientHeight || window.innerHeight);

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.domElement.className = 'absolute inset-0 block h-full w-full';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);

    const mouseTarget = new THREE.Vector2(0, 0);
    const mouseCurrent = new THREE.Vector2(0, 0);
    const resolution = new THREE.Vector2(width, height);
    const imageSize = new THREE.Vector2(1376, 768);

    const loader = new THREE.TextureLoader();
    const texture = loader.load('/login-silk.jpg', (loaded) => {
      const img = loaded.image as { width?: number; height?: number } | undefined;
      if (img?.width && img?.height) {
        imageSize.set(img.width, img.height);
      }
      renderer.render(scene, camera);
    });
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.minFilter = THREE.LinearFilter;
    texture.magFilter = THREE.LinearFilter;
    texture.wrapS = THREE.ClampToEdgeWrapping;
    texture.wrapT = THREE.ClampToEdgeWrapping;

    const geometry = new THREE.PlaneGeometry(2, 2);
    const material = new THREE.ShaderMaterial({
      vertexShader: PHOTO_SILK_VERTEX,
      fragmentShader: PHOTO_SILK_FRAGMENT,
      depthWrite: false,
      depthTest: false,
      uniforms: {
        uMap: { value: texture },
        uTime: { value: 0 },
        uMouse: { value: mouseCurrent },
        uResolution: { value: resolution },
        uImageSize: { value: imageSize },
        uDark: { value: themeRef.current === 'dark' ? 1.0 : 0.0 },
      },
    });

    const quad = new THREE.Mesh(geometry, material);
    scene.add(quad);

    const onPointerMove = (event: PointerEvent) => {
      mouseTarget.x = (event.clientX / Math.max(1, window.innerWidth)) * 2 - 1;
      mouseTarget.y = -((event.clientY / Math.max(1, window.innerHeight)) * 2 - 1);
    };

    const onResize = () => {
      const w = container.clientWidth || window.innerWidth;
      const h = Math.max(1, container.clientHeight || window.innerHeight);
      resolution.set(w, h);
      renderer.setSize(w, h);
    };

    window.addEventListener('pointermove', onPointerMove, { passive: true });
    window.addEventListener('resize', onResize);

    let rafId = 0;
    let lastTs = performance.now();
    let elapsed = 0;

    const tick = (now: number) => {
      const dt = Math.min((now - lastTs) / 1000, 0.05);
      lastTs = now;
      if (!reducedMotion) elapsed += dt;

      mouseCurrent.lerp(mouseTarget, 0.045);
      const darkTarget = themeRef.current === 'dark' ? 1.0 : 0.0;
      material.uniforms.uTime.value = elapsed;
      material.uniforms.uDark.value += (darkTarget - material.uniforms.uDark.value) * 0.08;

      renderer.render(scene, camera);
      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(tick);
      }
    };

    renderer.render(scene, camera);
    if (!reducedMotion) {
      rafId = window.requestAnimationFrame(tick);
    }

    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('resize', onResize);
      geometry.dispose();
      material.dispose();
      texture.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, []);

  return (
    <div
      ref={containerRef}
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 overflow-hidden bg-stage"
    >
      {/* 无 WebGL 或首帧纹理加载前的静默实拍托底，确保零黑屏闪烁 */}
      <img
        src="/login-silk.jpg"
        alt=""
        className="h-full w-full object-cover opacity-90"
      />
    </div>
  );
}

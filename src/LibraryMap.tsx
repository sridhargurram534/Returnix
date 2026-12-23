import { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Activity, ArrowRight, BookOpen, Box, ChevronDown, CircleHelp, Compass, RotateCcw, Search, LibraryBig } from 'lucide-react';
import { api } from './api';

type Copy = {
  id: number; title: string; author: string; subject: string; copy_code: string; rack_slot: string;
  condition: string; available: boolean; first_publish_year?: number | null;
};
type Rack = { id: string; copies: Copy[] };

function rackIdOf(slot: string) {
  const parts = String(slot || '').split('-').filter(Boolean);
  return parts.length > 1 ? parts.slice(0, -1).join('-') : (parts[0] || 'UNASSIGNED');
}

function slotPosition(slot: string) {
  const suffix = String(slot || '').split('-').at(-1) || '';
  const match = suffix.match(/^([A-Z])(\d+)$/i);
  if (match) return { shelf: Math.max(0, Math.min(3, match[1].toUpperCase().charCodeAt(0) - 65)), number: Math.max(1, Math.min(10, Number(match[2]))) };
  // The seeded catalog uses a numeric slot suffix (01–40), distributed over A–D.
  const ordinal = Math.max(1, Number(suffix) || 1);
  return { shelf: Math.min(3, Math.floor((ordinal - 1) / 10)), number: ((ordinal - 1) % 10) + 1 };
}

function subjectColor(subject: string) {
  const colors = ['#b86c4f', '#66896f', '#d2b175', '#66809a', '#94785f', '#777ba0', '#538b89'];
  let hash = 0;
  for (const char of subject || 'General') hash = (hash * 31 + char.charCodeAt(0)) | 0;
  return colors[Math.abs(hash) % colors.length];
}

function makeLabel(text: string) {
  const canvas = document.createElement('canvas');
  canvas.width = 512; canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.fillStyle = '#183f35'; ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#f6f1e5'; ctx.font = '700 48px Arial'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(text, canvas.width / 2, canvas.height / 2, 480);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

function RackScene({ racks, selectedRack, selectedCopyId, onSelect }: {
  racks: Rack[]; selectedRack: string; selectedCopyId: number | null; onSelect: (copy: Copy) => void;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const onSelectRef = useRef(onSelect); onSelectRef.current = onSelect;
  const selectedCopyRef = useRef(selectedCopyId); selectedCopyRef.current = selectedCopyId;
  const [sceneError, setSceneError] = useState('');

  useEffect(() => {
    const host = hostRef.current;
    if (!host || !racks.length) return;
    let renderer: THREE.WebGLRenderer;
    try { renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false }); }
    catch { setSceneError('3D rendering is unavailable in this browser. Use the rack and slot list below.'); return; }
    setSceneError('');
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.domElement.setAttribute('role', 'img');
    renderer.domElement.setAttribute('aria-label', 'Interactive 3D library rack map. Drag to rotate, scroll to zoom, and select book spines.');
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene(); scene.background = new THREE.Color('#eef1eb');
    const camera = new THREE.PerspectiveCamera(39, 1, 0.1, 80);
    camera.position.set(5.4, 4.1, 6.8);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true; controls.dampingFactor = .075; controls.minDistance = 4.2; controls.maxDistance = 16;
    controls.maxPolarAngle = Math.PI * .48; controls.target.set(0, .8, 0);
    scene.add(new THREE.HemisphereLight('#fffdf6', '#617468', 2.1));
    const sun = new THREE.DirectionalLight('#fff6db', 2.5); sun.position.set(5, 12, 8); sun.castShadow = true; sun.shadow.mapSize.set(1024, 1024); scene.add(sun);
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(44, 34), new THREE.MeshStandardMaterial({ color: '#e6e9e1', roughness: .95 }));
    floor.rotation.x = -Math.PI / 2; floor.position.y = -.13; floor.receiveShadow = true; scene.add(floor);
    const grid = new THREE.GridHelper(32, 32, '#b5c0b5', '#d0d8ce'); grid.position.y = -.11; scene.add(grid);
    const pickables: THREE.Mesh[] = [];
    const bookMeshes = new Map<number, THREE.Mesh>();
    const rackW = 3.2, rackH = 3.15, rackD = 1.05;
    const frameMaterial = new THREE.MeshStandardMaterial({ color: '#74573e', roughness: .68, metalness: .02 });
    const shelfMaterial = new THREE.MeshStandardMaterial({ color: '#a8825b', roughness: .65 });
    const backMaterial = new THREE.MeshStandardMaterial({ color: '#d5c3a6', roughness: .9 });
    const rackColumns = Math.min(4, Math.max(1, Math.ceil(Math.sqrt(racks.length))));
    racks.forEach((rack, index) => {
      const column = index % rackColumns; const row = Math.floor(index / rackColumns);
      const rackGroup = new THREE.Group();
      rackGroup.position.set((column - (rackColumns - 1) / 2) * 4.25, 0, (row - (Math.ceil(racks.length / rackColumns) - 1) / 2) * 3.7);
      scene.add(rackGroup);
      const isSelected = rack.id === selectedRack;
      const plinth = new THREE.Mesh(new THREE.BoxGeometry(rackW + .3, .09, rackD + .2), new THREE.MeshStandardMaterial({
        color: isSelected ? '#6b9673' : '#d2d7ce', emissive: isSelected ? '#315c3a' : '#000000', emissiveIntensity: isSelected ? .2 : 0,
        roughness: .8,
      }));
      plinth.position.set(0, -.04, .02); rackGroup.add(plinth);
      const back = new THREE.Mesh(new THREE.BoxGeometry(rackW, rackH, .12), backMaterial); back.position.set(0, rackH / 2, -.48); back.receiveShadow = true; rackGroup.add(back);
      for (const x of [-rackW / 2, rackW / 2]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(.13, rackH + .12, rackD), frameMaterial);
        post.position.set(x, rackH / 2, 0); post.castShadow = true; rackGroup.add(post);
      }
      for (const y of [.05, .82, 1.59, 2.36, 3.13]) {
        const shelf = new THREE.Mesh(new THREE.BoxGeometry(rackW + .14, .14, rackD), shelfMaterial);
        shelf.position.set(0, y, 0); shelf.castShadow = true; shelf.receiveShadow = true; rackGroup.add(shelf);
      }
      const labelTexture = makeLabel(`RACK ${rack.id}`);
      if (labelTexture) {
        const label = new THREE.Sprite(new THREE.SpriteMaterial({ map: labelTexture, transparent: false }));
        label.scale.set(1.45, .36, 1); label.position.set(0, 2.89, .54); rackGroup.add(label);
      }
      const shelfRows = 4, slotsPerShelf = 10;
      // The final rack-slot token is the physical shelf letter and slot number (for example A4).
      // Put each copy at that exact coordinate so the 3D rack agrees with the location inspector.
      rack.copies.slice(0, shelfRows * slotsPerShelf).forEach(copy => {
        const { shelf: shelfIndex, number: slotNumber } = slotPosition(copy.rack_slot);
        const width = .17 + ((copy.id * 7) % 5) * .012;
        const height = .54 + ((copy.id * 13) % 9) * .028;
        const x = -1.2 + (slotNumber - 1) * .267;
        const y = .16 + shelfIndex * .77 + height / 2;
        const color = new THREE.Color(copy.available ? '#759779' : '#a88763');
        const book = new THREE.Mesh(new THREE.BoxGeometry(width, height, .68), new THREE.MeshStandardMaterial({ color, roughness: .8 }));
        book.position.set(x, y, .03); book.rotation.z = ((copy.id % 5) - 2) * .018;
        book.castShadow = true; book.userData.copy = copy; book.userData.baseColor = color.clone();
        rackGroup.add(book); pickables.push(book); bookMeshes.set(copy.id, book);
        const stripe = new THREE.Mesh(new THREE.BoxGeometry(width * .7, .025, .008), new THREE.MeshBasicMaterial({ color: '#f4e8c7' }));
        stripe.position.set(0, height * .21, .344); book.add(stripe);
      });
      // Shelf letters and numbered slot marks make the physical coordinates readable at a glance.
      for (let shelfIndex = 0; shelfIndex < shelfRows; shelfIndex++) {
        const shelfTagTexture = makeLabel(String.fromCharCode(65 + shelfIndex));
        if (shelfTagTexture) {
          const shelfTag = new THREE.Sprite(new THREE.SpriteMaterial({ map: shelfTagTexture }));
          shelfTag.scale.set(.2, .2, 1); shelfTag.position.set(-1.58, .52 + shelfIndex * .77, .58); rackGroup.add(shelfTag);
        }
        for (let slotNumber = 1; slotNumber <= slotsPerShelf; slotNumber++) {
          const numberTexture = makeLabel(String(slotNumber).padStart(2, '0'));
          if (!numberTexture) continue;
          const marker = new THREE.Sprite(new THREE.SpriteMaterial({ map: numberTexture }));
          marker.scale.set(.2, .1, 1); marker.position.set(-1.2 + (slotNumber - 1) * .267, .13 + shelfIndex * .77, .58); rackGroup.add(marker);
        }
      }
    });
    const resize = () => {
      const width = host.clientWidth || 640; const height = host.clientHeight || 470;
      renderer.setSize(width, height, false); camera.aspect = width / height; camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize); observer.observe(host); resize();
    const raycaster = new THREE.Raycaster(); const pointer = new THREE.Vector2();
    let down: { x: number; y: number } | null = null;
    const intersect = (event: PointerEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1);
      raycaster.setFromCamera(pointer, camera);
      return raycaster.intersectObjects(pickables, false)[0]?.object as THREE.Mesh | undefined;
    };
    const pointerDown = (event: PointerEvent) => { down = { x: event.clientX, y: event.clientY }; };
    const pointerMove = (event: PointerEvent) => { const hit = intersect(event); renderer.domElement.style.cursor = hit ? 'pointer' : 'grab'; };
    const pointerUp = (event: PointerEvent) => {
      if (down && Math.hypot(event.clientX - down.x, event.clientY - down.y) < 5) {
        const hit = intersect(event); if (hit?.userData.copy) onSelectRef.current(hit.userData.copy as Copy);
      }
      down = null;
    };
    renderer.domElement.addEventListener('pointerdown', pointerDown);
    renderer.domElement.addEventListener('pointermove', pointerMove);
    renderer.domElement.addEventListener('pointerup', pointerUp);
    renderer.domElement.addEventListener('pointerleave', () => { renderer.domElement.style.cursor = 'grab'; });
    renderer.domElement.style.cursor = 'grab';
    renderer.domElement.style.touchAction = 'none';
    let frame = 0;
    const animate = () => {
      frame = requestAnimationFrame(animate); controls.update();
      bookMeshes.forEach((mesh, id) => {
        const mat = mesh.material as THREE.MeshStandardMaterial;
        mat.emissive.set(id === selectedCopyRef.current ? '#d4a85f' : '#000000');
        mat.emissiveIntensity = id === selectedCopyRef.current ? .42 : 0;
      });
      renderer.render(scene, camera);
    };
    animate();
    return () => {
      cancelAnimationFrame(frame); observer.disconnect(); controls.dispose();
      renderer.domElement.removeEventListener('pointerdown', pointerDown);
      renderer.domElement.removeEventListener('pointermove', pointerMove);
      renderer.domElement.removeEventListener('pointerup', pointerUp);
      scene.traverse(object => {
        if (object instanceof THREE.Mesh) { object.geometry.dispose(); const materials = Array.isArray(object.material) ? object.material : [object.material]; materials.forEach(material => material.dispose()); }
        if (object instanceof THREE.Sprite) object.material.dispose();
      });
      renderer.dispose(); renderer.domElement.remove();
    };
  }, [racks, selectedRack]);

  return <div className="library-scene-wrap"><div className="scene-hint"><span><Compass size={14}/> DRAG TO ROTATE</span><span>Shelves A–D · Slots 01–10 · Scroll to zoom</span></div><div className="library-scene" ref={hostRef}/>{sceneError&&<div className="scene-error" role="status">{sceneError}</div>}<div className="scene-legend"><span><i className="legend-available"/> Available</span><span><i className="legend-loan"/> On loan</span><span><i className="legend-selected"/> Selected</span></div></div>;
}

export default function LibraryMap({ onNotice }: { onNotice: (message: string) => void }) {
  const [copies, setCopies] = useState<Copy[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const [selectedRackId, setSelectedRackId] = useState('');
  const [selectedCopy, setSelectedCopy] = useState<Copy | null>(null);
  const [availability, setAvailability] = useState('All copies');
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true); setError('');
    (async () => {
      try {
        const first = await api<any>('/api/books?page=1&limit=100');
        const all: Copy[] = [...first.books];
        for (let page = 2; page <= first.pages; page++) {
          const part = await api<any>(`/api/books?page=${page}&limit=100`);
          all.push(...part.books);
        }
        if (!cancelled) { setCopies(all); setSelectedRackId(rackIdOf(all[0]?.rack_slot || '')); setSelectedCopy(all[0] || null); }
      } catch (e) { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load the shelf map.'); }
      finally { if (!cancelled) setLoading(false); }
    })();
    return () => { cancelled = true; };
  }, [version]);

  const racks = useMemo<Rack[]>(() => {
    const grouped = new Map<string, Copy[]>();
    copies.forEach(copy => { const id = rackIdOf(copy.rack_slot); grouped.set(id, [...(grouped.get(id) || []), copy]); });
    return [...grouped].map(([id, items]) => ({ id, copies: items.sort((a, b) => a.rack_slot.localeCompare(b.rack_slot, undefined, { numeric: true })) })).sort((a, b) => a.id.localeCompare(b.id));
  }, [copies]);
  const visibleCopies = useMemo(() => {
    const q = search.trim().toLowerCase();
    return copies.filter(copy => (!q || `${copy.title} ${copy.author} ${copy.copy_code} ${copy.rack_slot} ${copy.subject}`.toLowerCase().includes(q)) &&
      (availability === 'All copies' || (availability === 'Available' ? copy.available : !copy.available)));
  }, [copies, search, availability]);
  const selectedRack = racks.find(rack => rack.id === selectedRackId) || racks[0];
  const shelfCopies = selectedRack?.copies || [];
  // Focus the model on one rack so printed shelf letters and slot numbers remain legible.
  const sceneRacks = selectedRack ? [selectedRack] : [];
  const openCopy = (copy: Copy) => { setSelectedCopy(copy); setSelectedRackId(rackIdOf(copy.rack_slot)); };
  const refresh = () => { setVersion(value => value + 1); onNotice('Library map refreshed from the live catalog'); };

  return <div className="content library-map-page">
    <section className="workspace-heading map-heading"><div><div className="eyebrow">NORTHFIELD · COLLECTION WAYFINDING</div><h1>Library map</h1><p>Explore every rack, shelf, and catalog copy in a spatial view.</p></div><button className="outline-btn" onClick={refresh} disabled={loading}><Activity size={15}/>{loading ? 'Loading shelves…' : 'Refresh map'}</button></section>
    <section className="map-summary" aria-label="Collection map summary"><div><span className="map-summary-icon"><Box size={17}/></span><span><small>CATALOG COPIES</small><b>{copies.length.toLocaleString()}</b></span></div><div><span className="map-summary-icon"><LibraryBig size={17}/></span><span><small>RACKS MAPPED</small><b>{racks.length.toLocaleString()}</b></span></div><div><span className="map-summary-icon"><BookOpen size={17}/></span><span><small>AVAILABLE</small><b>{copies.filter(copy => copy.available).length.toLocaleString()}</b></span></div><div className="map-summary-note"><CircleHelp size={16}/><span>Drag to rotate the view. Select a book to see its exact rack and slot.</span></div></section>
    {error&&<div className="form-error" role="alert">{error}</div>}
    <section className="map-layout">
      <div className="panel map-scene-panel"><div className="map-panel-heading"><div><h2>Spatial shelf view</h2><p>Detailed rack model · {selectedRack?.id || 'Loading racks'} · {selectedRack?.copies.length || 0} slots</p></div><button className="icon-button" aria-label="Reset the 3D view" onClick={() => setVersion(value => value + 1)}><RotateCcw size={16}/></button></div>{loading ? <div className="map-loading"><span className="loading-orbit"/>Loading the collection map…</div> : <RackScene racks={sceneRacks} selectedRack={selectedRackId} selectedCopyId={selectedCopy?.id || null} onSelect={openCopy}/>}</div>
      <aside className="map-inspector">
        <div className="panel rack-browser"><div className="map-panel-heading"><div><h2>Rack explorer</h2><p>Choose a physical rack</p></div><span className="rack-count">{racks.length} racks</span></div><label className="rack-select-label" htmlFor="rack-select">RACK NUMBER</label><div className="rack-select-wrap"><LibraryBig size={15}/><select id="rack-select" value={selectedRack?.id || ''} onChange={event => { setSelectedRackId(event.target.value); setSelectedCopy(null); }}><option value="" disabled>Select a rack</option>{racks.map(rack => <option key={rack.id} value={rack.id}>{rack.id} · {rack.copies.length} copies</option>)}</select><ChevronDown size={14}/></div><div className="rack-slot-list" aria-label="Book slots in selected rack">{shelfCopies.map((copy, index) => <button key={copy.id} className={`rack-slot ${copy.available ? 'slot-available' : 'slot-loan'} ${selectedCopy?.id === copy.id ? 'slot-selected' : ''}`} onClick={() => openCopy(copy)} title={`${copy.rack_slot} · ${copy.title}`}><small>{copy.rack_slot.split('-').at(-1)}</small><span>{String(index + 1).padStart(2, '0')}</span></button>)}</div><div className="slot-note">Physical slot label shown above · {shelfCopies.length} copies in this rack</div></div>
        <div className="panel selected-copy-card"><div className="map-panel-heading"><div><h2>Selected copy</h2><p>Catalog and location details</p></div>{selectedCopy&&<span className={`pill ${selectedCopy.available ? 'green' : 'amber'}`}>{selectedCopy.available ? 'Available' : 'On loan'}</span>}</div>{selectedCopy ? <><div className="selected-book-title"><span className="selected-book-icon"><BookOpen size={19}/></span><span><b>{selectedCopy.title}</b><small>{selectedCopy.author}</small></span></div><div className="copy-details-grid"><div><small>RACK</small><b>{rackIdOf(selectedCopy.rack_slot)}</b></div><div><small>SLOT</small><b>{selectedCopy.rack_slot.split('-').at(-1)}</b></div><div><small>COPY ID</small><b>{selectedCopy.copy_code}</b></div><div><small>CONDITION</small><b>{selectedCopy.condition || 'Good'}</b></div><div><small>SUBJECT</small><b>{selectedCopy.subject || 'General'}</b></div><div><small>PUBLISHED</small><b>{selectedCopy.first_publish_year || 'Not listed'}</b></div></div><button className="panel-link" onClick={() => onNotice(`Selected ${selectedCopy.copy_code} · rack ${selectedCopy.rack_slot}`)}>Use this location <ArrowRight size={14}/></button></> : <div className="map-empty">Select a book spine or slot to inspect its location.</div>}</div>
      </aside>
    </section>
    <section className="panel map-directory"><div className="map-panel-heading"><div><h2>Find a book or slot</h2><p>Search all copies and jump to their location</p></div><span className="rack-count">{visibleCopies.length.toLocaleString()} results</span></div><div className="map-directory-tools"><label className="table-search"><Search size={15}/><input value={search} onChange={event => setSearch(event.target.value)} placeholder="Title, author, copy ID, or rack slot" aria-label="Search books and rack slots"/></label><select value={availability} onChange={event => setAvailability(event.target.value)} aria-label="Filter by availability"><option>All copies</option><option>Available</option><option>On loan</option></select></div><div className="map-result-list">{visibleCopies.slice(0, 12).map(copy => <button key={copy.id} className="map-result" onClick={() => openCopy(copy)}><span className="map-result-spine" style={{ backgroundColor: subjectColor(copy.subject) }}/><span><b>{copy.title}</b><small>{copy.author} · {copy.copy_code}</small></span><code>{copy.rack_slot}</code><i className={`pill ${copy.available ? 'green' : 'amber'}`}>{copy.available ? 'Available' : 'On loan'}</i><ArrowRight size={15}/></button>)}</div>{visibleCopies.length > 12&&<div className="map-directory-foot">Showing 12 of {visibleCopies.length.toLocaleString()} results. Refine the search to narrow locations.</div>}{!loading&&!visibleCopies.length&&<div className="map-empty">No books or slots match that search.</div>}</section>
  </div>;
}


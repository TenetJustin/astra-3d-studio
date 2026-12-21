import assert from 'node:assert/strict';
import { Vector3, Mesh, Raycaster, ExtrudeGeometry } from 'three';
import { footprintShape } from './footprint.js';

const outer = [[0,0],[24,0],[24,18],[0,18]];
const hole = [[8,6],[16,6],[16,12],[8,12]];
const identity = x => x;
for (const shell of [outer, [...outer].reverse()]) {
  for (const courtyard of [hole, [...hole].reverse()]) {
    const profile = footprintShape({outer:shell,holes:[courtyard]},identity,identity);
    const mesh = new Mesh(new ExtrudeGeometry(profile, {depth:9,bevelEnabled:false}));
    mesh.rotation.x = -Math.PI/2;
    mesh.updateMatrixWorld();
    const hit = (a,d) => new Raycaster(new Vector3(...a),new Vector3(...d)).intersectObject(mesh)[0];
    assert.ok(!hit([12,15,9],[0,-1,0]), 'courtyard must be open to the sky');
    assert.ok(hit([4,15,9],[0,-1,0]), 'roof is missing');
    for (const dir of [[1,0,0],[-1,0,0],[0,0,1],[0,0,-1]]) {
      const expected = dir[0] ? 4 : 3;
      const wall = hit([12,4,9],dir);
      assert.ok(wall && Math.abs(wall.distance-expected)<1e-6, 'courtyard wall invisible along '+dir);
    }
    assert.ok(hit([-3,4,9],[1,0,0]), 'outside wall is invisible');
  }
}
console.log('PASS courtyard roof, opening, four inside walls, outside wall, all winding combinations');

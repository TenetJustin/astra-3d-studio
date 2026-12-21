import { Shape, Path, Vector2, ShapeUtils } from 'three';

export function footprintShape(p, X, Z) {
  // Three.js r180 does not always correct hole winding. Orient after the Z flip.
  function ring(points, clockwise) {
    const vertices = points.map(([x,z]) => new Vector2(X(x), -Z(z)));
    if (ShapeUtils.isClockWise(vertices) !== clockwise) vertices.reverse();
    return vertices;
  }
  const shape = new Shape(ring(p.outer, true));
  shape.holes = p.holes.map(h => new Path(ring(h, false)));
  return shape;
}

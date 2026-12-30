# The engine as it is

The source lives in another repository. This page describes what it does today.

## Scene

`loadScene` reads a scene file. Every object has a mesh, a position and a size in metres, set by number.

## Renderer

`renderFrame` draws each object with one call. A draw gets one matrix, set as a constant before the call.
There are no GPU buffers besides the meshes.
The frame holds colour and depth. No pass writes normals.

## Editor

`selection` holds one object. The commands `delete` and `duplicate` work on that one object.

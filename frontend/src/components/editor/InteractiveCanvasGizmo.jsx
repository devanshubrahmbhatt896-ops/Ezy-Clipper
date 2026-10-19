import React, { useState, useEffect, useRef, useCallback } from 'react';

/**
 * Interactive 2D Transform Gizmo inspired by Konva / Figma patterns.
 * Provides bounding box selection, 8-point resize handles, top rotation stem,
 * and coordinate translation between viewport screen space and project canvas space.
 */
export default function InteractiveCanvasGizmo({
  selectedElement,
  elementType = 'text', // 'text' | 'clip'
  viewportWidth = 360,
  viewportHeight = 640,
  canvasWidth = 1080,
  canvasHeight = 1920,
  onUpdateTransform,
}) {
  const [dragAction, setDragAction] = useState(null);
  const [snapGuides, setSnapGuides] = useState({ x: false, y: false });

  // Ratio from project canvas (e.g. 1080x1920) to viewport screen pixels
  const scaleRatioX = viewportWidth / Math.max(1, canvasWidth);
  const scaleRatioY = viewportHeight / Math.max(1, canvasHeight);

  // Drag listener (must be called unconditionally before any early return)
  useEffect(() => {
    if (!dragAction) return;

    const handleMouseMove = (e) => {
      const deltaScreenX = e.clientX - dragAction.startX;
      const deltaScreenY = e.clientY - dragAction.startY;

      if (dragAction.type === 'move') {
        const deltaCanvasX = deltaScreenX / scaleRatioX;
        const deltaCanvasY = deltaScreenY / scaleRatioY;

        let nextPosX = Math.round(dragAction.initPosX + deltaCanvasX);
        let nextPosY = Math.round(dragAction.initPosY + deltaCanvasY);

        // Center snapping threshold (15 canvas pixels)
        const snapThreshold = 15;
        let snapX = false;
        let snapY = false;

        if (Math.abs(nextPosX) < snapThreshold) {
          nextPosX = 0;
          snapX = true;
        }
        if (Math.abs(nextPosY) < snapThreshold) {
          nextPosY = 0;
          snapY = true;
        }

        setSnapGuides({ x: snapX, y: snapY });

        onUpdateTransform?.({
          position_x: nextPosX,
          position_y: nextPosY,
        });
      } else if (dragAction.type === 'resize') {
        const handle = dragAction.handle;
        let scaleDelta = 0;

        if (handle.includes('e') || handle.includes('s')) {
          scaleDelta = (deltaScreenX + deltaScreenY) / 200;
        } else {
          scaleDelta = -(deltaScreenX + deltaScreenY) / 200;
        }

        const nextScale = Math.max(0.2, Math.min(4.0, Math.round((dragAction.initScale + scaleDelta) * 100) / 100));
        onUpdateTransform?.({ scale: nextScale });
      } else if (dragAction.type === 'rotate') {
        // Calculate angle from center to mouse cursor
        const dx = e.clientX - dragAction.centerScreenX;
        const dy = e.clientY - dragAction.centerScreenY;
        const radians = Math.atan2(dy, dx);
        let degrees = Math.round((radians * 180) / Math.PI) + 90; // +90 because stem is at top

        if (degrees > 180) degrees -= 360;
        if (degrees < -180) degrees += 360;

        // Snapping to 0, 90, 180, -90
        if (Math.abs(degrees) < 5) degrees = 0;
        if (Math.abs(degrees - 90) < 5) degrees = 90;
        if (Math.abs(degrees + 90) < 5) degrees = -90;

        onUpdateTransform?.({ rotation: degrees });
      }
    };

    const handleMouseUp = () => {
      setDragAction(null);
      setSnapGuides({ x: false, y: false });
    };

    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [dragAction, scaleRatioX, scaleRatioY, onUpdateTransform]);

  if (!selectedElement) return null;

  // Extract transform properties from element
  let posX = 0;
  let posY = 0;
  let scale = 1.0;
  let rotation = 0.0;
  let elemWidth = 240;
  let elemHeight = 80;

  if (elementType === 'text') {
    posX = Number(selectedElement.position_x) || 0;
    posY = Number(selectedElement.position_y) || 0;
    scale = Number(selectedElement.scale) || 1.0;
    rotation = Number(selectedElement.rotation) || 0.0;
    elemWidth = Math.max(120, (Number(selectedElement.font_size) || 36) * ((selectedElement.text || 'Text').length * 0.6));
    elemHeight = Math.max(48, (Number(selectedElement.font_size) || 36) * 1.5);
  } else if (elementType === 'clip') {
    const t = selectedElement.transform || {};
    posX = Number(t.position_x) || 0;
    posY = Number(t.position_y) || 0;
    scale = Number(t.scale) || 1.0;
    rotation = Number(t.rotation) || 0.0;
    elemWidth = canvasWidth * 0.8;
    elemHeight = canvasHeight * 0.8;
  }

  // Convert canvas center-anchored coords to viewport pixel coords
  // Canvas center is (canvasWidth / 2, canvasHeight / 2)
  const centerScreenX = (canvasWidth / 2 + posX) * scaleRatioX;
  const centerScreenY = (canvasHeight / 2 + posY) * scaleRatioY;

  const boxWidthScreen = elemWidth * scale * scaleRatioX;
  const boxHeightScreen = elemHeight * scale * scaleRatioY;

  const halfW = boxWidthScreen / 2;
  const halfH = boxHeightScreen / 2;

  // Handle Drag Start
  const handleMouseDown = (e, actionType, handleId = null) => {
    e.stopPropagation();
    e.preventDefault();

    setDragAction({
      type: actionType, // 'move' | 'resize' | 'rotate'
      handle: handleId,
      startX: e.clientX,
      startY: e.clientY,
      initPosX: posX,
      initPosY: posY,
      initScale: scale,
      initRotation: rotation,
      centerScreenX,
      centerScreenY,
    });
  };

  const handles = [
    { id: 'nw', x: -halfW, y: -halfH, cursor: 'nwse-resize' },
    { id: 'n',  x: 0,      y: -halfH, cursor: 'ns-resize' },
    { id: 'ne', x: halfW,  y: -halfH, cursor: 'nesw-resize' },
    { id: 'e',  x: halfW,  y: 0,      cursor: 'ew-resize' },
    { id: 'se', x: halfW,  y: halfH,  cursor: 'nwse-resize' },
    { id: 's',  x: 0,      y: halfH,  cursor: 'ns-resize' },
    { id: 'sw', x: -halfW, y: halfH,  cursor: 'nesw-resize' },
    { id: 'w',  x: -halfW, y: 0,      cursor: 'ew-resize' },
  ];

  return (
    <div
      className="interactive-canvas-gizmo-container"
      style={{
        position: 'absolute',
        top: 0,
        left: 0,
        width: `${viewportWidth}px`,
        height: `${viewportHeight}px`,
        pointerEvents: 'none',
        overflow: 'hidden',
        zIndex: 30,
      }}
    >
      {/* Snap guide lines */}
      {snapGuides.x && (
        <div
          style={{
            position: 'absolute',
            left: `${viewportWidth / 2}px`,
            top: 0,
            bottom: 0,
            width: '1px',
            backgroundColor: '#06b6d4',
            boxShadow: '0 0 6px #06b6d4',
            zIndex: 99,
          }}
        />
      )}
      {snapGuides.y && (
        <div
          style={{
            position: 'absolute',
            top: `${viewportHeight / 2}px`,
            left: 0,
            right: 0,
            height: '1px',
            backgroundColor: '#06b6d4',
            boxShadow: '0 0 6px #06b6d4',
            zIndex: 99,
          }}
        />
      )}

      {/* Selected Element Bounding Box */}
      <div
        className="gizmo-bounding-box"
        style={{
          position: 'absolute',
          left: `${centerScreenX}px`,
          top: `${centerScreenY}px`,
          width: `${boxWidthScreen}px`,
          height: `${boxHeightScreen}px`,
          transform: `translate(-50%, -50%) rotate(${rotation}deg)`,
          border: '1.5px dashed #8b5cf6',
          boxShadow: '0 0 8px rgba(139, 92, 246, 0.4)',
          pointerEvents: 'auto',
          cursor: dragAction?.type === 'move' ? 'grabbing' : 'grab',
          boxSizing: 'border-box',
        }}
        onMouseDown={(e) => handleMouseDown(e, 'move')}
      >
        {/* Rotation handle stem and circle */}
        <div
          style={{
            position: 'absolute',
            left: '50%',
            bottom: '100%',
            width: '1px',
            height: '24px',
            backgroundColor: '#8b5cf6',
            transform: 'translateX(-50%)',
            pointerEvents: 'none',
          }}
        />
        <div
          title="Drag to rotate"
          style={{
            position: 'absolute',
            left: '50%',
            bottom: 'calc(100% + 24px)',
            width: '12px',
            height: '12px',
            backgroundColor: '#ffffff',
            border: '2px solid #8b5cf6',
            borderRadius: '50%',
            transform: 'translate(-50%, 50%)',
            cursor: 'crosshair',
            boxShadow: '0 0 6px rgba(0,0,0,0.6)',
          }}
          onMouseDown={(e) => handleMouseDown(e, 'rotate')}
        />

        {/* 8 Resize Handles */}
        {handles.map((h) => (
          <div
            key={h.id}
            title={`Resize ${h.id.toUpperCase()}`}
            style={{
              position: 'absolute',
              left: `${halfW + h.x}px`,
              top: `${halfH + h.y}px`,
              width: '8px',
              height: '8px',
              backgroundColor: '#ffffff',
              border: '1.5px solid #8b5cf6',
              borderRadius: '2px',
              transform: 'translate(-50%, -50%)',
              cursor: h.cursor,
              boxShadow: '0 0 4px rgba(0,0,0,0.5)',
            }}
            onMouseDown={(e) => handleMouseDown(e, 'resize', h.id)}
          />
        ))}

        {/* Center crosshair */}
        <div
          style={{
            position: 'absolute',
            left: '50%',
            top: '50%',
            width: '6px',
            height: '6px',
            backgroundColor: '#06b6d4',
            borderRadius: '50%',
            transform: 'translate(-50%, -50%)',
            pointerEvents: 'none',
          }}
        />
      </div>
    </div>
  );
}

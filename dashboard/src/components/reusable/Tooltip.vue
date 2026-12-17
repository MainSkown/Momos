<template>
  <span ref="triggerRef" class="tooltip" :class="{ 'tooltip--block': block }" @mouseenter="showTooltip" @mouseleave="hideTooltip" @mousemove="updateTooltipPosition">
    <span class="tooltip-trigger" :class="{ 'tooltip-trigger--block': block }">
      <slot />
    </span>

    <Teleport to="body">
      <Transition name="tooltip-fade">
        <div v-if="visible" ref="boxRef" class="tooltip-text" :class="boxClasses" :style="tooltipStyle">
          <div class="tooltip-body">
            <slot name="content">{{ message }}</slot>
          </div>
        </div>
      </Transition>
    </Teleport>
  </span>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, type CSSProperties } from "vue";

const props = withDefaults(
  defineProps<{
    message?: string;
    offset?: number;
    maxWidth?: string;
    align?: "center" | "start";
    block?: boolean;
  }>(),
  {
    offset: 10,
    maxWidth: "280px",
    align: "center",
    block: false,
  },
);

const triggerRef = ref<HTMLElement | null>(null);
const boxRef = ref<HTMLElement | null>(null);
const visible = ref(false);
// The box's height is only known once it is in the DOM, so it stays
// invisible until the first measurement has chosen its placement.
const measured = ref(false);
const placement = ref<"above" | "below" | "overlay">("above");
const position = ref({ x: 0, y: 0 });
// How far the box's own center had to shift from the trigger's center to
// stay on-screen (see updateTooltipPosition) - applied to the arrow so it
// still points at the trigger even when the box itself is off-center.
const arrowOffset = ref(0);

// Keep the box at least this far from the viewport edge - a trigger
// closer to the edge than this pushes the box inward instead of letting
// it (or its centered arrow) run past the edge. Comfortably more than
// the box's own box-shadow bleed (--shadow-red-subtle), so the glow
// never reads as the box itself touching the edge.
const VIEWPORT_MARGIN = 24;

// The CSS nudges an above/below box this far further from the trigger than
// `offset` (see --tooltip-shift), so the fit checks must reserve it too.
const PLACEMENT_SHIFT = 10;

function parsePixels(value: string): number {
  const parsed = parseFloat(value);
  return Number.isNaN(parsed) ? 280 : parsed;
}

const boxClasses = computed(() => ({
  "tooltip-text--start": props.align === "start",
  "tooltip-text--below": placement.value === "below",
  "tooltip-text--overlay": placement.value === "overlay",
}));

const tooltipStyle = computed<CSSProperties>(() => ({
  left: `${position.value.x}px`,
  top: `${position.value.y}px`,
  "--tooltip-shift": `${PLACEMENT_SHIFT}px`,
  ...(measured.value ? {} : { visibility: "hidden" }),
  "--tooltip-max-height": `calc(100vh - ${2 * VIEWPORT_MARGIN}px)`,
  maxWidth: `min(${props.maxWidth}, calc(100vw - ${2 * VIEWPORT_MARGIN}px))`,
  "--tooltip-arrow-offset": `${arrowOffset.value}px`,
}));

function positionVertically(trigger: DOMRect, boxHeight: number) {
  const gap = props.offset + PLACEMENT_SHIFT;
  const spaceAbove = trigger.top - gap - VIEWPORT_MARGIN;
  const spaceBelow = window.innerHeight - trigger.bottom - gap - VIEWPORT_MARGIN;

  if (boxHeight <= spaceAbove) {
    placement.value = "above";
    position.value.y = trigger.top - props.offset;
  } else if (boxHeight <= spaceBelow) {
    placement.value = "below";
    position.value.y = trigger.bottom + props.offset;
  } else {
    placement.value = "overlay";
    const lowestTop = window.innerHeight - boxHeight - VIEWPORT_MARGIN;
    position.value.y = Math.min(Math.max(trigger.top, VIEWPORT_MARGIN), lowestTop);
  }
}

const updateTooltipPosition = () => {
  const trigger = triggerRef.value;
  if (!trigger) return;

  const rect = trigger.getBoundingClientRect();
  const desiredX = rect.left + rect.width / 2;

  // The box's actual rendered width is content-dependent (see the
  // `width: max-content` comment below) and isn't known until after it's
  // in the DOM, so clamp against the worst case (its configured max
  // width) - this can never let it overflow, even if the real box ends
  // up narrower and so isn't perfectly centered on the trigger.
  const effectiveMaxWidth = Math.min(
    parsePixels(props.maxWidth),
    window.innerWidth - 2 * VIEWPORT_MARGIN,
  );
  const halfWidth = effectiveMaxWidth / 2;
  const minX = halfWidth + VIEWPORT_MARGIN;
  const maxX = window.innerWidth - halfWidth - VIEWPORT_MARGIN;
  const clampedX = Math.min(Math.max(desiredX, minX), maxX);

  position.value.x = clampedX;

  positionVertically(rect, boxRef.value?.getBoundingClientRect().height ?? 0);

  const maxArrowOffset = Math.max(0, halfWidth - 12);
  arrowOffset.value = Math.min(
    Math.max(desiredX - clampedX, -maxArrowOffset),
    maxArrowOffset,
  );
};

const showTooltip = async () => {
  visible.value = true;
  updateTooltipPosition();
  await nextTick();
  if (!visible.value) return;
  updateTooltipPosition();
  measured.value = true;
};

const hideTooltip = () => {
  visible.value = false;
  measured.value = false;
};
</script>

<style scoped>
.tooltip {
  position: relative;
  display: inline-flex;
}

.tooltip--block {
  display: flex;
  width: 100%;
}

.tooltip-trigger {
  display: inline-flex;
}

.tooltip-trigger--block {
  display: flex;
  width: 100%;
}

.tooltip-text {
  position: fixed;
  z-index: 1000;
  pointer-events: none;
  background-color: var(--black);
  color: var(--text-white);
  border: 1px solid var(--border-primary);
  box-shadow: var(--shadow-red-subtle);
  padding: var(--spacing-sm) var(--spacing-md);
  font-family: var(--font-mono);
  font-size: 0.75rem;
  line-height: 1.3;
  letter-spacing: 0.5px;
  /* A fixed-position element with only `left` set (no `right`) and no
     explicit width should shrink-to-fit its content, but `width: auto`
     can instead collapse to a minimum-content width in this positioning
     context - each word (even each character, with overflow-wrap:
     anywhere) then wraps onto its own line, rendering as a single-
     character-wide vertical column. `width: max-content` forces sizing
     to the content's natural (unwrapped) width, still capped by the
     inline max-width style below it. */
  width: max-content;
  white-space: normal;
  overflow-wrap: anywhere;
  text-align: center;
  visibility: visible;
  opacity: 1;
  transform: translate(-50%, -100%) translateY(calc(-1 * var(--tooltip-shift)));
  transition: opacity var(--transition-fast), transform var(--transition-fast), visibility var(--transition-fast);
}

.tooltip-text--start {
  text-align: left;
  white-space: pre-wrap;
}

/* The cap lives on an inner wrapper because `overflow: hidden` on the box
   itself would clip its arrow, which is drawn outside the box. */
.tooltip-body {
  max-height: calc(var(--tooltip-max-height) - 2 * var(--spacing-sm) - 2px);
  overflow: hidden;
}

.tooltip-text--below {
  transform: translate(-50%, 0) translateY(var(--tooltip-shift));
}

.tooltip-text--overlay {
  transform: translate(-50%, 0);
}

.tooltip-text--overlay::after {
  display: none;
}

.tooltip-text::after {
  content: "";
  position: absolute;
  top: 100%;
  /* Offset by how far the box itself had to shift to stay on-screen (see
     updateTooltipPosition), so the arrow keeps pointing at the trigger
     instead of just the box's own (possibly off-center) midpoint. */
  left: calc(50% + var(--tooltip-arrow-offset, 0px));
  margin-left: -6px;
  border-width: 6px;
  border-style: solid;
  border-color: var(--border-primary) transparent transparent transparent;
}

.tooltip-text--below::after {
  top: auto;
  bottom: 100%;
  border-color: transparent transparent var(--border-primary) transparent;
}

.tooltip-fade-enter-active,
.tooltip-fade-leave-active {
  transition: opacity var(--transition-fast), transform var(--transition-fast);
}

.tooltip-text--overlay.tooltip-fade-enter-from,
.tooltip-text--overlay.tooltip-fade-leave-to {
  transform: translate(-50%, 0);
}

.tooltip-text--below.tooltip-fade-enter-from,
.tooltip-text--below.tooltip-fade-leave-to {
  transform: translate(-50%, 0) translateY(5px);
}

.tooltip-fade-enter-from,
.tooltip-fade-leave-to {
  opacity: 0;
  transform: translate(-50%, -100%) translateY(-5px);
}
</style>

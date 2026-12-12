<template>
  <div class="border field">
    <div class="row">
      <span class="text-red" style="padding-left: 10px">{{ t("overview.footholds") }}</span>
    </div>
    <div class="separator" />

    <div class="column footholds-body">
      <div v-if="showEmptyState" class="text-center text-gray no-footholds">
        {{ emptyText ?? t("footholds.no_footholds_opened") }}
      </div>

      <div v-else class="column footholds-list scrollable-panel">
        <div
          v-for="foothold in footholdsToShow"
          :key="foothold.id"
          class="border foothold-card"
          :class="foothold.reachable ? '' : 'foothold-unreachable text-gray'"
        >
          <div class="row foothold-header" @click="toggleExpanded(foothold)">
            <span class="material-icons-outlined">
              {{ isExpanded(foothold.id) ? "expand_less" : "expand_more" }}
            </span>
            <span class="truncate-text foothold-identity">
              {{ foothold.username }}@{{ foothold.host }} ({{ foothold.protocol }})
            </span>
            <span class="foothold-badges">
              <span>{{ foothold.reachable ? t("footholds.reachable") : t("footholds.unreachable") }}</span>
              <span>{{ foothold.scouted ? t("footholds.scouted") : t("footholds.not_scouted") }}</span>
            </span>
          </div>

          <div v-if="!foothold.reachable && foothold.unreachable_reason" class="foothold-unreachable-reason">
            {{ foothold.unreachable_reason }}
          </div>

          <div v-if="isExpanded(foothold.id)" class="board-columns scrollable-panel">
            <div v-for="column in COLUMNS" :key="column.status" class="board-column">
              <div
                class="row board-column-header"
                :class="column.status === 'tested_vulnerable' ? 'severity-critical' : 'text-gray'"
              >
                <span class="truncate-text">{{ t(column.labelKey) }}</span>
                <span class="column-count">{{ vectorsFor(foothold.id, column.status).length }}</span>
              </div>

              <div
                v-for="vector in vectorsFor(foothold.id, column.status)"
                :key="vector.id"
                class="border vector-card"
                :class="column.status === 'tested_vulnerable' ? 'severity-critical' : ''"
              >
                <span
                  v-if="vector.linked_vulnerability_id"
                  class="material-icons-outlined vector-reported-icon"
                  :title="t('attack_vectors.reported')"
                  >task_alt</span
                >
                <span class="vector-description">{{ vector.description }}</span>
              </div>

              <span v-if="vectorsFor(foothold.id, column.status).length === 0" class="text-gray no-vectors-in-column"
                >—</span
              >
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useMomosStore } from "@/store/momos_store";
import type { AttackVectorStatus, ResponseFoothold } from "@/api/types.gen";

const props = defineProps<{
  // When provided, the board is purely data-driven and skips the store/
  // displayTargetId path below entirely, mirroring AttackVectors.vue's own
  // `vectors` prop - this is for History's reuse of this component.
  footholds?: ResponseFoothold[];
  // Overrides the "no running target" message for the data-driven case.
  emptyText?: string;
}>();

const { t } = useI18n();
const store = useMomosStore();

const COLUMNS: { status: AttackVectorStatus; labelKey: string }[] = [
  { status: "pending", labelKey: "attack_vectors.status_pending" },
  { status: "testing", labelKey: "attack_vectors.status_testing" },
  { status: "tested_vulnerable", labelKey: "attack_vectors.status_tested_vulnerable" },
  { status: "tested_not_vulnerable", labelKey: "attack_vectors.status_tested_not_vulnerable" },
  { status: "inconclusive", labelKey: "attack_vectors.status_inconclusive" },
];

const isDataDriven = computed(() => props.footholds !== undefined);

// Footholds are per-target, but (like AttackVectors) this card is
// project-wide - only one target can ever be running in a project at a
// time.
const runningTargetId = computed(() => store.getRunningTarget(store.openedProject));

// Which target's footholds to show - follows runningTargetId while a run
// is live, but deliberately does NOT clear back to null when the run
// ends (see AttackVectors.vue's own displayTargetId for the full
// rationale). Unused entirely in data-driven mode.
const displayTargetId = ref<string | null>(runningTargetId.value);

const expandedFootholdIds = ref<Set<string>>(new Set());
const requestedFootholdIds = ref<Set<string>>(new Set());

const footholdsToShow = computed(() => {
  if (isDataDriven.value) return props.footholds ?? [];
  if (!displayTargetId.value) return [];
  return store.getFootholds(displayTargetId.value);
});

const showEmptyState = computed(() =>
  isDataDriven.value ? (props.footholds?.length ?? 0) === 0 : !displayTargetId.value,
);

function isExpanded(footholdId: string) {
  return expandedFootholdIds.value.has(footholdId);
}

function vectorsFor(footholdId: string, status: AttackVectorStatus) {
  return store.getFootholdAttackVectors(footholdId).filter((v) => v.status === status);
}

function toggleExpanded(foothold: ResponseFoothold) {
  const expanded = new Set(expandedFootholdIds.value);
  if (expanded.has(foothold.id)) {
    expanded.delete(foothold.id);
  } else {
    expanded.add(foothold.id);
    loadSubVectors(foothold);
  }
  expandedFootholdIds.value = expanded;
}

async function loadSubVectors(foothold: ResponseFoothold) {
  if (requestedFootholdIds.value.has(foothold.id)) return;
  requestedFootholdIds.value = new Set(requestedFootholdIds.value).add(foothold.id);
  await store.loadFootholdAttackVectors(foothold.project_id, foothold.target_id, foothold.id);
}

async function loadForTarget(targetID: string | null) {
  if (targetID) await store.loadFootholds(store.openedProject, targetID);
}

onMounted(() => {
  if (!isDataDriven.value) loadForTarget(displayTargetId.value);
});

watch(runningTargetId, (newTarget) => {
  if (isDataDriven.value || !newTarget) return;
  displayTargetId.value = newTarget;
  loadForTarget(newTarget);
});

// Switching projects entirely - the previous project's target has nothing
// to do with this one's board, so (unlike a run simply ending) this does
// reset back to null when nothing is running in the newly opened project.
watch(
  () => store.openedProject,
  (newProject) => {
    if (isDataDriven.value) return;
    displayTargetId.value = store.getRunningTarget(newProject);
    loadForTarget(displayTargetId.value);
  },
);
</script>

<style scoped lang="css">
.footholds-body {
  flex: 1;
  min-height: 0;
  padding: 8px;
  box-sizing: border-box;
}

.no-footholds {
  margin: auto;
}

.footholds-list {
  gap: 8px;
  overflow: auto;
  height: 100%;
}

.foothold-card {
  padding: 8px;
}

.foothold-header {
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.foothold-identity {
  flex: 1;
}

.foothold-badges {
  display: flex;
  gap: 10px;
  font-size: 0.8rem;
  flex-shrink: 0;
}

.foothold-unreachable-reason {
  font-size: 0.8rem;
  padding-left: 28px;
}

.board-columns {
  display: flex;
  gap: 8px;
  margin-top: 8px;
  overflow: auto;
}

.board-column {
  flex: 1 1 0;
  min-width: 140px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-right: 8px;
}

.board-column:not(:last-child) {
  border-right: 1px solid var(--border-primary);
}

.board-column-header {
  justify-content: space-between;
  font-size: 0.75rem;
  font-weight: bold;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--border-primary);
}

.column-count {
  flex-shrink: 0;
}

.vector-card {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  padding: 6px;
  font-size: 0.8rem;
}

.vector-reported-icon {
  font-size: 1rem;
  line-height: 1.2;
  flex-shrink: 0;
}

.vector-description {
  overflow-wrap: break-word;
}

.no-vectors-in-column {
  font-size: 0.8rem;
  text-align: center;
}
</style>

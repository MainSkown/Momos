<template>
  <div class="border" style="padding-bottom: 5px">
    <span class="text-red" style="padding-left: 10px">
      {{ $t("targets.targets") }}</span
    >
    <div class="separator" />

    <!-- Table -->
    <div class="flex flex-center" style="margin-top: 5px;">
      <div class="column table">
        <!-- Head-row -->
        <div class="row table-row">
          <!-- Name -->
          <div class="border cell text-center text-bold">
            <span>{{ $t("targets.name") }}</span>
          </div>
          <!-- Target -->
          <div class="border cell text-center text-bold">
            <span>{{ $t("targets.target") }}</span>
          </div>
          <!-- Settings -->
          <div class="border run-cell" />
          <div class="border small-cell" />
          <div class="border small-cell" />
          <div class="border small-cell" />
        </div>

        <!-- Target Rows -->
        <div
          class="column scrollable-panel"
          style="max-height: 200px; width: 100%"
        >
          <div
            class="row table-row"
            v-for="t in store.getProjectsTargets(store.openedProject)"
            :key="t.id"
          >
            <div class="border cell text-center truncate-text">
              <span>{{ t.name }}</span>
            </div>
            <div class="border cell text-center">
              <span>{{ getTarget(t) || $t("targets.no_target") }} </span>
            </div>

            <!-- Start/pause target scan -->
            <div class="border run-cell">
              <AgentRunButton
                :target="t"
                @update:status="(s) => (runStatusByTarget[t.id] = s)"
              />
            </div>

            <!-- Settings button -->
            <div
              class="button border small-cell"
              :class="{ disabled: isTargetBusy(t) }"
              @click="!isTargetBusy(t) && (showDialogFor = t.id)"
            >
              <span class="material-icons-outlined" data-fallback="✕">
                settings
              </span>
            </div>

            <!-- Generate report button -->
            <div
              class="button border small-cell generate-report-button"
              :class="{ disabled: isTargetBusy(t) }"
              @click="!isTargetBusy(t) && generateReport(t)"
            >
              <span class="material-icons-outlined" data-fallback="✕">
                description
              </span>
            </div>

            <!-- Delete button-->
            <div
              class="button border small-cell"
              :class="{ disabled: isTargetBusy(t) }"
              @click="!isTargetBusy(t) && (toDelete = t.id)"
            >
              <span class="material-icons-outlined" data-fallback="✕">
                delete_outline
              </span>

              <Dialog
                v-if="toDelete === t.id"
                :visible="toDelete === t.id"
                :title="$t('targets.to_delete')"
                :no-close-button="true"
              >
                <span
                  class="text-center flex-center"
                  style="margin-bottom: 20px"
                  >{{ $t("targets.delete_info") }}</span
                >
                <div
                  class="row flex-center gap-high"
                  style="padding-inline: 10px"
                >
                  <button
                    class="button border"
                    style="flex-grow: 1"
                    @click="
                      deleteTarget(toDelete);
                      toDelete = '';
                    "
                  >
                    <span>{{ $t("universal.yes") }}</span>
                  </button>
                  <button
                    class="button border"
                    style="flex-grow: 1"
                    @click="toDelete = ''"
                  >
                    <span>{{ $t("universal.no") }}</span>
                  </button>
                </div>
              </Dialog>
            </div>

            <!-- Settings Dialog -->
            <TargetSettingsDialog
              v-if="showDialogFor == t.id"
              :visible="showDialogFor == t.id"
              @update:visible="
                (v) => {
                  if (!v) showDialogFor = '';
                }
              "
              :target="t"
            />
          </div>

          <div
            class="border text-center"
            v-if="store.getProjectsTargets(store.openedProject).length === 0"
          >
            {{ $t("targets.no_targets") }}
          </div>
        </div>
        <div class="add-button button border" @click="addTarget">{{$t('targets.add_new_target')}}</div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from "vue";
import { useMomosStore } from "@/store/momos_store";
import { getTarget, type tTarget } from "@/types";
import { toast } from "vue3-toastify";
import { useI18n } from "vue-i18n";
import TargetSettingsDialog from "./TargetSettingsDialog.vue";
import Dialog from "../reusable/Dialog.vue";
import AgentRunButton from "./AgentRunButton.vue";
import { downloadFile } from "@/utils/download";

const { t: $t } = useI18n();
const store = useMomosStore();

const showDialogFor = ref<string>("");
const toDelete = ref<string>("");

// Populated from each row's own AgentRunButton (@update:status) - the
// store's isRunning() below only reflects a target actively executing
// (cleared the instant a run pauses, see AgentService._run_agent's
// finally block), which used to leave the settings/delete buttons
// clickable on a merely-paused-or-interrupted run. Editing (e.g. clearing
// task_duration) or deleting a target out from under a paused run is what
// this map exists to block - keyed by target id since each row tracks its
// own target's run independently.
const runStatusByTarget = reactive<Record<string, string | null>>({});
const BLOCKING_RUN_STATUSES = new Set(["running", "paused", "interrupted"]);

function loadTargets() {
  store.loadTargets(store.openedProject);
}

function isRunning(t: tTarget): boolean {
  return store.getRunningTarget(store.openedProject) === t.id;
}

// Whether the settings/delete buttons should be blocked for this target -
// true for the whole lifetime of a run (running, paused, or interrupted),
// not just while it's actively executing. isRunning(t) is kept alongside
// runStatusByTarget as a defensive fallback (it's driven by a separate,
// already-reliable websocket/poll path) rather than replaced by it.
function isTargetBusy(t: tTarget): boolean {
  return isRunning(t) || BLOCKING_RUN_STATUSES.has(runStatusByTarget[t.id] ?? "");
}

onMounted(() => {
  loadTargets();
  store.loadRunningTarget(store.openedProject);
});

// Load targets when opened project changes
watch(
  () => store.openedProject,
  (newProject, oldProject) => {
    if (newProject !== oldProject) {
      store.loadTargets(store.openedProject);
      store.loadRunningTarget(store.openedProject);
    }
  },
);

const target = ref<string>("");

function addTarget() {  
  store.addTarget2Project($t('targets.new_target'), store.openedProject);
}

function deleteTarget(id: string) {
  store.deleteTarget(id);
}

function todayIsoDate(): string {
  return new Date().toISOString().slice(0, 10);
}

async function generateReport(t: tTarget) {
  try {
    await downloadFile(
      `/api/target/${t.id}/report`,
      `${t.name}-report-${todayIsoDate()}.pdf`,
    );
  } catch {
    toast.error($t("targets.report_generation_failed"));
  }
}
</script>

<style scoped lang="css">
.input-field {
  width: 100%;
}

.disabled {
  opacity: 0.4;
  pointer-events: none;
  cursor: not-allowed;
}

.table {
  width: calc(100% - 10px);
}

.table-row {
  display: flex;
  width: 100%;
}

.table-row > div {
  margin-left: -1px;
}

.table-row > div:first-child {
  margin-left: 0;
}

.cell {
  flex: 1 1 0px;
  padding: 5px 8px;
  min-width: 0;
}

.small-cell {
  flex: 0 0 40px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.run-cell {
  flex: 0 0 92px;
  display: flex;
  align-items: center;
  justify-content: center;
}
</style>

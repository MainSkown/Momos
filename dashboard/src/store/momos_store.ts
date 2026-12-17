import { defineStore } from "pinia";
import {
  getAllProjects,
  postProject,
  deleteProject,
  postTarget,
  getAllTargetsInProject,
  deleteTarget,
  updateTarget,
  getOllamaDownloadQueueDetails,
  type OllamaDownloadProgress,
  downloadOllamaModel,
  importOllamaModel,
  type ModelPullingUpdate,
  type ModelJobAccepted,
  isProjectAgentRunning,
  type AgentRunStatus,
  type ProjectSettings,
  getTargetAttackVectors,
  type ResponseAttackVector,
  type AttackVectorUpdate,
  getTargetFootholds,
  getFootholdAttackVectors,
  type ResponseFoothold,
  type ResponseFootholdAttackVector,
  type FootholdUpdate,
  type FootholdAttackVectorUpdate,
  getProjectTestSessions,
  getTestSession,
  deleteTestSession,
  type TestSessionResponse,
  type TestSessionDetailResponse,
  type TestSessionOutcome,
  type TestSessionUpdate as TestSessionUpdateMessage,
  getUserSettings,
  type UserSettings,
  getOllamaConnection,
  type OllamaConnectionPublic,
  getProjectScope,
  updateProjectScope,
  submitAuthorizationAcknowledgment,
  getAcknowledgmentStatus,
  discoverProjectHosts,
} from "@/api";
import type { tProject, tTarget } from "@/types";
import { useWebSocketClient } from "@/websockets/websocket_client";
import { toast } from "vue3-toastify";

type tCmd = { line: string; type: "cmd" | "error" | "user" | "system"; user?: string };

type tDownloadObject = {
  model_name: string;
  download_start: number;
  last_progress: OllamaDownloadProgress | null;
  last_update_time: number | null;
  status: string;
};

interface State {
  openedProject: string;
  projects: tProject[];
  targets: tTarget[];
  cmd_outputs: {
    [project_id: string]: { [session: string]: tCmd[] };
  };
  download_queue: tDownloadObject[];
  running_targets: {
    [project_id: string]: string | null;
  };
  project_settings: {
    [project_id: string]: ProjectSettings;
  };
  attack_vectors: {
    [target_id: string]: ResponseAttackVector[];
  };
  footholds: {
    [target_id: string]: ResponseFoothold[];
  };
  foothold_attack_vectors: {
    [foothold_id: string]: ResponseFootholdAttackVector[];
  };
  // History's own state - a project-keyed list (for HistoryList.vue,
  // refreshed via loadSessions whenever the project or its filters
  // change) plus a session-keyed detail cache (for SessionDetail.vue,
  // loaded on demand - see loadSessionDetail). Kept separate because the
  // list and the detail carry different shapes (TestSessionDetailResponse
  // adds vector_counts/vulnerability_count, derived server-side only for
  // one session at a time).
  sessions: {
    [project_id: string]: TestSessionResponse[];
  };
  session_detail: {
    [session_id: string]: TestSessionDetailResponse;
  };
  // Global, user-wide preferences (notification toggles, accent color, the
  // live concurrency cap) - a singleton, unlike every other map above
  // which is keyed per project/target/session. Null until loadUserSettings
  // resolves at least once (app boot - see main.ts) so a reader (e.g. the
  // notification websocket hooks below) can tell "not loaded yet" apart
  // from "loaded, every toggle off".
  user_settings: UserSettings | null;
  // The saved Ollama connection (mode + remote_url + whether a remote key is
  // stored, never the key itself - see OllamaConnectionPublic). Null until
  // loadOllamaConnection resolves at least once, same convention as
  // user_settings above.
  ollama_connection: OllamaConnectionPublic | null;
}

// Registered once for the app's lifetime (not per-component-mount, unlike
// _downloadModelHook below) - loadRunningTarget can be called repeatedly
// (once per project switch) without stacking duplicate hooks.
let runningTargetHookRegistered = false;

function registerRunningTargetHook() {
  if (runningTargetHookRegistered) return;
  runningTargetHookRegistered = true;

  const ws_client = useWebSocketClient();
  ws_client.add_hook("AgentRunStatus", (message) => {
    if (message.error) return;

    const statusMessage = message as AgentRunStatus;
    const store = useMomosStore();

    store.running_targets[statusMessage.project_id] = statusMessage.running
      ? statusMessage.target_id
      : null;
  });
}

// Same singleton-guarded pattern as registerRunningTargetHook above -
// loadAttackVectors can be called once per Overview mount per target
// without ever stacking duplicate AttackVectorUpdate hooks.
let attackVectorHookRegistered = false;

function registerAttackVectorHook() {
  if (attackVectorHookRegistered) return;
  attackVectorHookRegistered = true;

  const ws_client = useWebSocketClient();
  ws_client.add_hook("AttackVectorUpdate", (message) => {
    if (message.error) return;

    const update = message as AttackVectorUpdate;
    const store = useMomosStore();
    const vectors = store.attack_vectors[update.target_id] ?? [];
    const index = vectors.findIndex((v) => v.id === update.vector.id);

    if (index === -1) {
      store.attack_vectors[update.target_id] = [...vectors, update.vector];
    } else {
      vectors[index] = update.vector;
      store.attack_vectors[update.target_id] = vectors;
    }
  });
}

let footholdHookRegistered = false;

function registerFootholdHook() {
  if (footholdHookRegistered) return;
  footholdHookRegistered = true;

  const ws_client = useWebSocketClient();
  ws_client.add_hook("FootholdUpdate", (message) => {
    if (message.error) return;

    const update = message as FootholdUpdate;
    const store = useMomosStore();
    const footholds = store.footholds[update.target_id] ?? [];
    const index = footholds.findIndex((f) => f.id === update.foothold.id);

    if (index === -1) {
      store.footholds[update.target_id] = [...footholds, update.foothold];
    } else {
      footholds[index] = update.foothold;
      store.footholds[update.target_id] = footholds;
    }
  });
}

let footholdAttackVectorHookRegistered = false;

function registerFootholdAttackVectorHook() {
  if (footholdAttackVectorHookRegistered) return;
  footholdAttackVectorHookRegistered = true;

  const ws_client = useWebSocketClient();
  ws_client.add_hook("FootholdAttackVectorUpdate", (message) => {
    if (message.error) return;

    const update = message as FootholdAttackVectorUpdate;
    const store = useMomosStore();
    const vectors = store.foothold_attack_vectors[update.vector.foothold_id] ?? [];
    const index = vectors.findIndex((v) => v.id === update.vector.id);

    if (index === -1) {
      store.foothold_attack_vectors[update.vector.foothold_id] = [...vectors, update.vector];
    } else {
      vectors[index] = update.vector;
      store.foothold_attack_vectors[update.vector.foothold_id] = vectors;
    }
  });
}

// Same singleton-guarded pattern as registerRunningTargetHook/
// registerAttackVectorHook above - loadSessions/loadSessionDetail can be
// called repeatedly (once per History mount, once per project/filter
// change) without ever stacking duplicate TestSessionUpdate hooks.
let testSessionHookRegistered = false;

function registerTestSessionHook() {
  if (testSessionHookRegistered) return;
  testSessionHookRegistered = true;

  const ws_client = useWebSocketClient();
  ws_client.add_hook("TestSessionUpdate", (message) => {
    if (message.error) return;

    const update = message as TestSessionUpdateMessage;
    const store = useMomosStore();

    const list = store.sessions[update.project_id] ?? [];
    const index = list.findIndex((s) => s.id === update.session.id);

    if (index === -1) {
      // A brand new session (a fresh Start, or a resume flipping a paused
      // one back to running - both still come through as a fresh row the
      // list hasn't seen yet if it was loaded before this target's
      // pipeline started) - prepended, not appended: History always
      // lists newest-first, same as the initial loadSessions ordering.
      store.sessions[update.project_id] = [update.session, ...list];
    } else {
      list[index] = update.session;
      store.sessions[update.project_id] = list;
    }

    // Patches an already-open SessionDetail's header live (outcome/
    // ended_at/active_seconds) - vector_counts/vulnerability_count are
    // left untouched here (this message doesn't carry them; they already
    // update live of their own accord via the existing AttackVectorUpdate
    // hook driving the Attack Vectors tab, and a stale count in the
    // header alone is a minor, self-correcting-on-reload cost).
    const existingDetail = store.session_detail[update.session.id];
    if (existingDetail) {
      store.session_detail[update.session.id] = {
        ...existingDetail,
        ...update.session,
      };
    }
  });
}

export const useMomosStore = defineStore("momos", {
  state: (): State => ({
    projects: [],
    targets: [],
    openedProject: "",
    cmd_outputs: {},
    download_queue: [],
    running_targets: {},
    project_settings: {},
    attack_vectors: {},
    footholds: {},
    foothold_attack_vectors: {},
    sessions: {},
    session_detail: {},
    user_settings: null,
    ollama_connection: null,
  }),

  getters: {
    getProjects: (state) => state.projects,
    getProjectsTargets: (state) => (projectID: string) =>
      state.targets.filter((t) => t.project_id === projectID),
    getRunningTarget: (state) => (projectID: string) =>
      state.running_targets[projectID] ?? null,
    getProjectSettings: (state) => (projectID: string) =>
      state.project_settings[projectID] ?? null,
    getAttackVectors: (state) => (targetID: string) =>
      state.attack_vectors[targetID] ?? [],
    getFootholds: (state) => (targetID: string) =>
      state.footholds[targetID] ?? [],
    getFootholdAttackVectors: (state) => (footholdID: string) =>
      state.foothold_attack_vectors[footholdID] ?? [],
    getSessions: (state) => (projectID: string) => state.sessions[projectID] ?? [],
    getSessionDetail: (state) => (sessionID: string) =>
      state.session_detail[sessionID] ?? null,
    getUserSettings: (state) => state.user_settings,
    getOllamaConnection: (state) => state.ollama_connection,
    getQueueObjectCompletion:
      (state) =>
      (model_name: string): { completed: number; total: number } => {
        const q = state.download_queue.find(
          (item) => item.model_name === model_name,
        );

        if (
          !q ||
          q.last_progress?.completed == null ||
          q.last_progress.total == null
        ) {
          return { completed: 0, total: 0 };
        }

        if (q.status === "done") {
          return { completed: 1, total: 1 };
        }

        return {
          completed: q.last_progress.completed,
          total: q.last_progress.total,
        };
      },
  },

  actions: {
    /* Projects */
    async reloadProjects() {
      const result = await getAllProjects();

      if (result.response?.status !== 200) {
        throw Error("Could not load projects");
      }

      this.projects = result.data || [];

      if (this.openedProject === "") {
        this.openedProject = this.projects.at(0)?.id || "";
      }
    },

    async addProject(
      name: string,
      base_model_name: string,
      parsing_model_name: string,
      host_range: string,
      port_range_start: number,
      port_range_end: number,
    ) {
      // Try adding project
      const result = await postProject({
        body: {
          name: name,
          base_model_name: base_model_name,
          parsing_model_name: parsing_model_name,
          host_range: host_range,
          port_range_start: port_range_start,
          port_range_end: port_range_end,
        },
      });

      if (result.response?.status !== 200 || result.data === undefined) {
        throw Error("Could not add new project");
      }

      this.projects.push(result.data);

      if (this.openedProject === "") {
        this.openedProject = this.projects.at(0)?.id || "";
      }
    },

    async getProjectScope(projectID: string) {
      const result = await getProjectScope({ path: { project_id: projectID } });

      if (result.response?.status !== 200 || result.data === undefined) {
        throw Error("Could not get project scope: " + projectID);
      }

      return result.data;
    },

    async updateProjectScope(
      projectID: string,
      host_range: string,
      port_range_start: number,
      port_range_end: number,
    ) {
      const result = await updateProjectScope({
        path: { project_id: projectID },
        body: {
          project_id: projectID,
          host_range: host_range,
          port_range_start: port_range_start,
          port_range_end: port_range_end,
        },
      });

      if (result.response?.status !== 200 || result.data === undefined) {
        throw Error("Could not update project scope: " + projectID);
      }

      return result.data;
    },

    async submitAcknowledgment(
      projectID: string,
      acknowledged_by: string,
      description: string,
    ) {
      const result = await submitAuthorizationAcknowledgment({
        path: { project_id: projectID },
        body: { acknowledged_by: acknowledged_by, description: description },
      });

      if (result.response?.status !== 200 || result.data === undefined) {
        throw Error("Could not submit authorization acknowledgment for project: " + projectID);
      }

      return result.data;
    },

    async getAcknowledgmentStatus(projectID: string) {
      const result = await getAcknowledgmentStatus({ path: { project_id: projectID } });

      if (result.response?.status !== 200 || result.data === undefined) {
        throw Error("Could not get acknowledgment status: " + projectID);
      }

      return result.data.is_acknowledged;
    },

    async discoverHosts(projectID: string) {
      const result = await discoverProjectHosts({ path: { project_id: projectID } });

      if (result.response?.status !== 200 || result.data === undefined) {
        throw Error("Could not run host discovery for project: " + projectID);
      }

      return result.data;
    },

    async deleteProject(projectID: string) {
      const result = await deleteProject({ path: { project_id: projectID } });

      if (result.response?.status !== 204) {
        throw Error("Could not delete project: " + projectID);
      }

      const removedTargetIds = this.targets
        .filter((target) => target.project_id === projectID)
        .map((target) => target.id);
      const removedSessionIds = (this.sessions[projectID] ?? []).map(
        (session) => session.id,
      );

      this.projects = this.projects.filter((project) => project.id !== projectID);
      this.targets = this.targets.filter((target) => target.project_id !== projectID);
      delete this.cmd_outputs[projectID];
      delete this.sessions[projectID];
      delete this.running_targets[projectID];

      for (const targetId of removedTargetIds) {
        delete this.attack_vectors[targetId];
        delete this.footholds[targetId];
      }
      for (const sessionId of removedSessionIds) {
        delete this.session_detail[sessionId];
      }

      if (this.openedProject === projectID) {
        this.openedProject = this.projects.at(0)?.id || "";
      }
    },

    /* Targets */
    async loadTargets(projectID: string) {
      const result = await getAllTargetsInProject({
        path: { project_id: projectID },
      });

      if (result.response?.status !== 200) {
        throw Error("Could not load targets");
      }

      this.targets = [
        ...this.targets,
        ...(result.data?.filter(
          // Filter out if for some reason loads the same targets
          (newT) => !this.targets.some((oldT) => oldT.id === newT.id),
        ) || []),
      ];
    },

    async addTarget2Project(
      name: string,
      projectID: string,
      ipv4?: string | null,
      ipv6?: string | null,
    ) {
      const result = await postTarget({
        body: {
          name: name,
          ipv4: ipv4 ?? null,
          ipv6: ipv6 ?? null,
          description: null,
          ports: null,
          task_duration: null
        },
        path: { project_id: projectID },
      });

      if (result.response?.status !== 200 || result.data === undefined) {
        throw Error("Could not add new target");
      }

      this.targets.push(result.data);
    },
    async deleteTarget(targetID: string) {
      const result = await deleteTarget({ path: { target_id: targetID } });

      if (result.response?.status !== 204) {
        throw Error("Could not delete target: " + targetID);
      }

      this.targets = this.targets.filter((t) => t.id !== targetID);
      delete this.attack_vectors[targetID];
      delete this.footholds[targetID];

      for (const projectID of Object.keys(this.running_targets)) {
        if (this.running_targets[projectID] === targetID) {
          this.running_targets[projectID] = null;
        }
      }
    },

    async updateTarget(target: tTarget) {
      const result = await updateTarget({
        body: { ...target },
        path: { target_id: target.id },
      });

      if (result.response?.status !== 200) {
        throw Error("Could not update target: " + target.id);
      }

      const index = this.targets.findIndex((t) => t.id === target.id);
      if (index === -1) {
        console.warn("updateTarget: target not found in store, skipping: " + target.id);
        return;
      }

      this.targets[index] = target;
    },

    setProjectSettings(projectID: string, settings: ProjectSettings) {
      this.project_settings[projectID] = settings;
    },

    /* User Settings */
    async loadUserSettings() {
      const result = await getUserSettings();

      if (result.error || result.data === undefined) {
        throw Error("Could not load user settings");
      }

      this.user_settings = result.data;
    },

    setUserSettings(settings: UserSettings) {
      this.user_settings = settings;
    },

    /* Ollama Connection */
    async loadOllamaConnection() {
      const result = await getOllamaConnection();

      if (result.error || result.data === undefined) {
        throw Error("Could not load Ollama connection");
      }

      this.ollama_connection = result.data;
    },

    setOllamaConnection(connection: OllamaConnectionPublic) {
      this.ollama_connection = connection;
    },

    async loadRunningTarget(projectID: string) {
      registerRunningTargetHook();

      const result = await isProjectAgentRunning({
        path: { project_id: projectID },
      });

      if (result.error || result.data === undefined) {
        throw Error("Could not load running target status: " + projectID);
      }

      this.running_targets[projectID] = result.data.running
        ? (result.data.target_id ?? null)
        : null;
    },

    async loadAttackVectors(projectID: string, targetID: string) {
      registerAttackVectorHook();

      const result = await getTargetAttackVectors({
        path: { project_id: projectID, target_id: targetID },
      });

      if (result.error || result.data === undefined) {
        throw Error("Could not load attack vectors: " + targetID);
      }

      this.attack_vectors[targetID] = result.data;
    },

    async loadFootholds(projectID: string, targetID: string) {
      registerFootholdHook();

      const result = await getTargetFootholds({
        path: { project_id: projectID, target_id: targetID },
      });

      if (result.error || result.data === undefined) {
        throw Error("Could not load footholds: " + targetID);
      }

      this.footholds[targetID] = result.data;
    },

    async loadFootholdAttackVectors(projectID: string, targetID: string, footholdID: string) {
      registerFootholdAttackVectorHook();

      const result = await getFootholdAttackVectors({
        path: { project_id: projectID, target_id: targetID, foothold_id: footholdID },
      });

      if (result.error || result.data === undefined) {
        throw Error("Could not load foothold attack vectors: " + footholdID);
      }

      this.foothold_attack_vectors[footholdID] = result.data;
    },

    /* --- History --- */
    async loadSessions(
      projectID: string,
      filters?: { target_id?: string; outcome?: TestSessionOutcome },
    ) {
      registerTestSessionHook();

      const result = await getProjectTestSessions({
        path: { project_id: projectID },
        query: {
          target_id: filters?.target_id,
          outcome: filters?.outcome,
        },
      });

      if (result.error || result.data === undefined) {
        throw Error("Could not load sessions for project: " + projectID);
      }

      this.sessions[projectID] = result.data;
    },

    async loadSessionDetail(sessionID: string): Promise<TestSessionDetailResponse> {
      registerTestSessionHook();

      const result = await getTestSession({ path: { session_id: sessionID } });

      if (result.error || result.data === undefined) {
        throw Error("Could not load session: " + sessionID);
      }

      this.session_detail[sessionID] = result.data;
      return result.data;
    },

    async deleteSession(sessionID: string) {
      const result = await deleteTestSession({ path: { session_id: sessionID } });

      if (result.response?.status !== 204) {
        throw Error("Could not delete session: " + sessionID);
      }

      delete this.session_detail[sessionID];
      for (const projectID of Object.keys(this.sessions)) {
        this.sessions[projectID] = (this.sessions[projectID] ?? []).filter(
          (s) => s.id !== sessionID,
        );
      }
    },

    /* --- Commands --- */
    pushCmdLine(
      project_id: string,
      session: string,
      line: string,
      type: tCmd["type"],
      user?: string,
    ) {
      if (!this.cmd_outputs[project_id]) this.cmd_outputs[project_id] = {};
      if (!this.cmd_outputs[project_id][session]) this.cmd_outputs[project_id][session] = [];

      this.cmd_outputs[project_id][session].push({
        line,
        type,
        user,
      });
    },

    /** Drops a closed session's own output history - called when a tab
     * closes (its own explicit close, or "exit"). Session names are never
     * reused (see kali_user.py's auto-numbering), so this is just plain
     * cleanup, not needed to avoid a future session inheriting stale
     * output - without it cmd_outputs would just grow forever across a
     * long console lifetime. */
    clearCmdLines(project_id: string, session: string) {
      delete this.cmd_outputs[project_id]?.[session];
    },

    /* --- Managing Ollama --- */
    async loadQueue() {
      const result = await getOllamaDownloadQueueDetails();

      if (result.error || result.data === undefined) {
        throw Error("Could not load queue details");
      }
      const queue = [result.data.current, ...result.data.queue];

      queue.forEach((name) => {
        if (name === null) return;
        // Already tracked (e.g. a previous loadQueue call) - skip re-adding
        // the entry and re-registering its websocket hook.
        if (this.download_queue.some((q) => q.model_name === name)) return;

        this._downloadModelHook(name);
      });
    },

    _downloadModelHook(model_name: string) {
      const download_obj: tDownloadObject = {
        model_name: model_name,
        last_progress: null,
        download_start: Date.now(),
        last_update_time: null,
        status: "queued",
      };

      // Add model to queue
      this.download_queue.push(download_obj);

      const ws_client = useWebSocketClient();

      // Listen to updates
      const hook = ws_client.add_hook("ModelPullingUpdate", (message) => {
        if (message.error) {
          console.error(message.error.message);
          return;
        }

        message = message as ModelPullingUpdate; // Convert message

        if (message.progress.model !== model_name) return;

        const queue_obj = this.download_queue.find(
          (q) => q.model_name === model_name,
        );

        if (queue_obj) {
          queue_obj.last_update_time = Date.now();
          const progress = message.progress;

          if (queue_obj.status === "queued") {
            queue_obj.download_start = Date.now();
          }

          queue_obj.status = progress.status;

          if (progress.completed && progress.total) {
            queue_obj.last_progress = progress;
          }
        }

        if (message.progress.status === "error") {
          this._removeFromQueue(model_name);
          hook?.delete();
          toast.error(
            `Failed to download model "${model_name}": ${message.progress.error ?? ""}`,
            { position: toast.POSITION.TOP_CENTER },
          );
          return;
        }

        // finished downloading
        if (message.progress.status === "success") {
          this._removeFromQueue(model_name);
          hook?.delete();
        }
      });
    },

    _removeFromQueue(model_name: string) {
      this.download_queue = this.download_queue.filter(
        (q) => q.model_name !== model_name,
      );
    },

    // Keyed on the name the server returns: it normalizes what was typed
    // ("llama3" -> "llama3:latest") and websocket updates use the normalized one.
    _queueAcceptedModelJob(
      result: { data?: ModelJobAccepted; error?: unknown; response?: Response },
      requested_name: string,
    ) {
      if (result.error || result.response?.status !== 202 || !result.data) {
        const detail = (result.error as { detail?: unknown } | undefined)?.detail;
        throw Error(
          typeof detail === "string"
            ? detail
            : "Could not download model: " + requested_name,
        );
      }

      this._downloadModelHook(result.data.model_name);
      return result.data.model_name;
    },

    async downloadModel(model_name: string) {
      const result = await downloadOllamaModel({ body: { model_name } });
      return this._queueAcceptedModelJob(result, model_name);
    },

    async importModel(model_name: string, weights_file: string) {
      const result = await importOllamaModel({
        body: { model_name, weights_file },
      });
      return this._queueAcceptedModelJob(result, model_name);
    },
  },
});

import { useStudioStore } from "@/store/studioStore";
import { AssetSheetModal, ExploreModal, PrototypeModal, SystemBoardModal } from "./GenerationModals";
import {
  AuditReportModal,
  ExportDeliverableModal,
  ExtractInspectorModal,
  InspectArtboardModal,
  SemanticInspectorModal,
} from "./InspectorModals";
import { BatchTransformModal, ReviewPinModal, StateExpansionModal } from "./IterationModals";
import { CreateProjectModal, ProductSpecModal, StyleTokensModal } from "./ProjectModals";
import { ReadinessModal } from "./ReadinessModal";
import { SettingsModal } from "./SettingsModal";
import { VersionCompareModal } from "./VersionCompareModal";

export function ModalHost() {
  const { modal, setModal } = useStudioStore();
  const close = () => setModal(null);

  if (!modal) return null;

  switch (modal.type) {
    case "create-project":
      return <CreateProjectModal open onClose={close} />;
    case "product-spec":
      return <ProductSpecModal open onClose={close} />;
    case "style-tokens":
      return <StyleTokensModal open onClose={close} />;
    case "explore":
      return <ExploreModal open parentBoard={modal.parentBoard} onClose={close} />;
    case "prototype":
      return (
        <PrototypeModal
          open
          initialScreens={modal.initialScreens}
          referenceArtboardIds={modal.referenceArtboardIds}
          onClose={close}
        />
      );
    case "system":
      return <SystemBoardModal open referenceArtboardIds={modal.referenceArtboardIds} onClose={close} />;
    case "assets":
      return <AssetSheetModal open onClose={close} />;
    case "review-pin":
      return <ReviewPinModal open board={modal.board} seedPins={modal.seedPins} onClose={close} />;
    case "states":
      return <StateExpansionModal open board={modal.board} onClose={close} />;
    case "batch-transform":
      return <BatchTransformModal open artboardIds={modal.artboardIds} onClose={close} />;
    case "audit-report":
      return <AuditReportModal open report={modal.report} onClose={close} />;
    case "semantic":
      return (
        <SemanticInspectorModal
          open
          boardId={modal.boardId}
          autoAnalyzeIfMissing={modal.autoAnalyzeIfMissing}
          onClose={close}
        />
      );
    case "extract":
      return <ExtractInspectorModal open board={modal.board} onClose={close} />;
    case "inspect":
      return <InspectArtboardModal open board={modal.board} onClose={close} />;
    case "readiness":
      return <ReadinessModal open onClose={close} />;
    case "export-deliverable":
      return <ExportDeliverableModal open result={modal.result} onClose={close} />;
    case "version-compare":
      return (
        <VersionCompareModal
          open
          pageId={modal.pageId}
          leftBoardId={modal.leftBoardId}
          rightBoardId={modal.rightBoardId}
          onClose={close}
        />
      );
    case "settings":
      return <SettingsModal open onClose={close} />;
  }
}

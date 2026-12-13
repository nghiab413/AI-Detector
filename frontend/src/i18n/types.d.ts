import type viAdmin from "./locales/vi/admin.json";
import type viAnalysis from "./locales/vi/analysis.json";
import type viAuth from "./locales/vi/auth.json";
import type viCalendar from "./locales/vi/calendar.json";
import type viCampaign from "./locales/vi/campaign.json";
import type viCommon from "./locales/vi/common.json";
import type viDashboard from "./locales/vi/dashboard.json";
import type viDeveloper from "./locales/vi/developer.json";
import type viDocuments from "./locales/vi/documents.json";
import type viErrors from "./locales/vi/errors.json";
import type viNotifications from "./locales/vi/notifications.json";
import type viProfile from "./locales/vi/profile.json";
import type viReview from "./locales/vi/review.json";
import type viUpload from "./locales/vi/upload.json";
import type viWorkspace from "./locales/vi/workspace.json";

declare module "i18next" {
  interface CustomTypeOptions {
    defaultNS: "common";
    resources: {
      common: typeof viCommon;
      admin: typeof viAdmin;
      auth: typeof viAuth;
      profile: typeof viProfile;
      analysis: typeof viAnalysis;
      dashboard: typeof viDashboard;
      developer: typeof viDeveloper;
      upload: typeof viUpload;
      errors: typeof viErrors;
      workspace: typeof viWorkspace;
      campaign: typeof viCampaign;
      calendar: typeof viCalendar;
      documents: typeof viDocuments;
      notifications: typeof viNotifications;
      review: typeof viReview;
    };
  }
}

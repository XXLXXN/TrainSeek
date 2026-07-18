import { AdminUsersPage } from "./pages/AdminUsersPage.jsx";
import { AuthPage } from "./pages/AuthPage.jsx";
import { HomePage } from "./pages/HomePage.jsx";
import { ResultsPage } from "./pages/ResultsPage.jsx";

const PAGES = {
  adminUsers: AdminUsersPage,
  auth: AuthPage,
  home: HomePage,
  results: ResultsPage
};

export function App({ bootstrap }) {
  const Page = PAGES[bootstrap.page];

  if (!Page) {
    throw new Error(`Unknown TrainSeek page: ${bootstrap.page}`);
  }

  return <Page bootstrap={bootstrap} />;
}

import { AppHeader } from "../components/AppHeader.jsx";
import { SearchForm } from "../components/SearchForm.jsx";
import { routeSearchParams } from "../lib/api.js";

export function HomePage({ bootstrap }) {
  const { currentUser, dates, error, form, isAdmin, urls } = bootstrap;

  function submit(nextForm) {
    try {
      window.localStorage.setItem("trainseek:last-route", JSON.stringify({ start: nextForm.start, end: nextForm.end }));
    } catch {
      // Local history is optional.
    }
    window.location.assign(`${urls.results}?${routeSearchParams(nextForm)}`);
  }

  return (
    <>
      <AppHeader currentUser={currentUser} isAdmin={isAdmin} urls={urls} />
      <main className="home-layout">
        <section className="home-intro">
          <h1>火车票查询</h1>
        </section>

        <section className="search-surface">
          {error ? <div className="inline-alert">{error}</div> : null}
          <SearchForm initialForm={form} dates={dates} currentUser={currentUser} onSubmit={submit} />
        </section>

      </main>
    </>
  );
}

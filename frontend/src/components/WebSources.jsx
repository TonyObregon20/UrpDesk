export default function WebSources({ sources = [], searchEntryPoint }) {
  if (!sources.length && !searchEntryPoint) return null;

  return (
    <div className="web-sources">
      {sources.length > 0 && (
        <div>
          <h4>Fuentes de internet</h4>
          <ul>
            {sources.map((source) => (
              <li key={source.url}>
                <a href={source.url} target="_blank" rel="noopener noreferrer">
                  {source.title}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      {searchEntryPoint && (
        <iframe
          className="google-search-attribution"
          title="Atribución de búsqueda de Google"
          sandbox="allow-popups allow-popups-to-escape-sandbox"
          srcDoc={searchEntryPoint}
        />
      )}
    </div>
  );
}

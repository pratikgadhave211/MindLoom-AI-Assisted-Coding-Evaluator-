"""Read-only evidence tools for a single authorized submission."""
from langchain_core.tools import tool


def make_evaluation_tools(reader):
    """Bind tools to the reader supplied by the evaluation worker."""
    @tool
    def get_overview(cursor: int = 0, include_files: bool = False, files_cursor: int = 0) -> dict:
        """Show evidence and turn IDs; optionally list submitted files with pagination."""
        return reader.overview(cursor, include_files, files_cursor)

    @tool
    def get_turn(turn_id: str, cursor: int = 0) -> dict:
        """Read recorded events for a turn; use the returned cursor for more."""
        return reader.turn(turn_id, cursor)

    @tool
    def get_event_context(event_id: str) -> dict:
        """Read one chat event and recorded related events from the same turn."""
        return reader.event_context(event_id)

    @tool
    def compare_file(path: str, start_line: int = 1) -> dict:
        """Compare a file in the initial and submitted snapshots, with bounded lines."""
        return reader.compare_file(path, start_line)

    @tool
    def get_test_results(cursor: int = 0) -> dict:
        """Read final submission checks and recorded test events; paginate with cursor."""
        result = reader.test_results(cursor)
        if result.get('final_checks', {}).get('status') not in (None, 'unavailable'):
            result['evidence_id'] = 'correctness'
        return result

    return [get_overview, get_turn, get_event_context, compare_file, get_test_results]

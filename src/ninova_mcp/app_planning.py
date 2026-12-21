"""Planning tools: GPA, relative grade, conflicts, degree plans, eligibility, remaining courses."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Annotated, Any

from .client import NinovaError
from .archive_client import ItuArchiveClient, ItuArchiveError
from .community_data import CrossCheckDataClient, CrossCheckDataError
from .credentials import credentials_available
from .graduation import summarize_graduation_plan
from .mode_params import check_mode_params, require_mode_params
from .obs_client import ObsClient, ObsError, ObsPublicClient
from .tool_params import publish_include_raw
from .tool_params import publish_parameter_schema as _publish_parameter_schema


class PlanningToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies the clients.

    ``plan_remaining_courses`` reads the archive through ``ArchiveHistoryToolsMixin``.
    """

    obs: ObsClient
    obs_public: ObsPublicClient
    archive: ItuArchiveClient
    prereq_crosscheck: CrossCheckDataClient
    obs_simulate_cumulative_gpa: Callable[..., dict[str, Any]]

    def gpa(
        self,
        mode: str,
        semester: str | int | float | None = None,
        projected_grades: dict[str, str] | None = None,
        include_official: bool | None = None,
        default_grade: str | None = None,
        extra_courses: list[dict[str, Any]] | None = None,
        target_gpa: float | None = None,
        current_gpa: float | None = None,
        current_credits: float | None = None,
        future_credits: float | None = None,
        retakes: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """GPA tool: ``term`` (obs_calculate_gpa), ``simulate`` (obs_simulate_cumulative_gpa)
        or ``target`` (calculate_target_gpa). Each mode returns what its old tool returned.
        """
        check_mode_params("gpa", "mode", mode, {
            "term": {"semester", "projected_grades", "include_official"},
            "simulate": {"semester", "projected_grades", "default_grade", "extra_courses", "target_gpa"},
            "target": {"current_gpa", "current_credits", "target_gpa", "future_credits", "retakes"},
        }, {
            "semester": semester, "projected_grades": projected_grades,
            "include_official": include_official, "default_grade": default_grade,
            "extra_courses": extra_courses, "target_gpa": target_gpa, "current_gpa": current_gpa,
            "current_credits": current_credits, "future_credits": future_credits, "retakes": retakes,
        })
        if mode == "term":
            return self.obs_calculate_gpa(
                semester=semester,
                projected_grades=projected_grades,
                include_official=True if include_official is None else include_official,
            )
        if mode == "simulate":
            return self.obs_simulate_cumulative_gpa(
                projected_grades=projected_grades,
                default_grade=default_grade,
                extra_courses=extra_courses,
                semester=semester,
                target_gpa=target_gpa,
            )
        require_mode_params(
            "gpa", "mode", mode, current_gpa=current_gpa, current_credits=current_credits,
            target_gpa=target_gpa, future_credits=future_credits,
        )
        assert current_gpa is not None and current_credits is not None
        assert target_gpa is not None and future_credits is not None
        return self.calculate_target_gpa(
            current_gpa=current_gpa,
            current_credits=current_credits,
            target_gpa=target_gpa,
            future_credits=future_credits,
            retakes=retakes,
        )

    def obs_calculate_gpa(
        self,
        semester: str | int | float | None = None,
        projected_grades: dict[str, str] | None = None,
        include_official: bool = True,
    ) -> dict[str, Any]:
        """Calculate a term GPA estimate and compare with the official term record.

        If ``projected_grades`` is given (e.g. ``{"BLG 223E": "AA", ...}``),
        those override the actual grade, which is useful for "what-if"
        scenarios. A key is a course code or a CRN of the term.
        """
        from .gpa import (
            calculate_gpa,
            compact_term_result,
            plan_credit_table,
            plan_rows,
            reconcile_credit_candidates,
            resolve_projection_keys,
            validate_projected_grades,
        )
        from .gpa_reference import attach_official_reference
        from .gpa_term import (
            credits_still_needed,
            every_course_failed,
            projection_status,
            read_official_reference,
            registered_rows,
            term_course,
            unmatched_projection_report,
        )
        from .output_shape import term_reference

        # A bad grade is rejected before OBS is contacted.
        validate_projected_grades(projected_grades)
        resolved = self.obs.resolve_semester(semester)
        registered = registered_rows(self.obs.list_registered_courses(resolved["akademikDonemId"]))

        # The graduation payload is read once. It supplies the credit and the
        # grade the registered-course endpoint leaves out (see gpa_term) and
        # the other attempts of each course.
        term_code = resolved.get("donemKodu")
        graduation_info = self._fetch_graduation_info()
        plan = plan_rows(graduation_info)
        credit_table = plan_credit_table(plan, term_code)
        plan_grades = self._plan_grade_lookup(graduation_info, term_code)

        courses: list[dict[str, Any]] = []
        missing_credits: list[str] = []
        for item in registered:
            course, credit_missing = term_course(
                item, credit_table=credit_table, plan_grades=plan_grades, plan=plan, term_code=term_code,
            )
            courses.append(course)
            if credit_missing:
                missing_credits.append(course["code"])

        reference = read_official_reference(
            lambda: self.obs.get_registration_status(), term_code,
            requested=include_official, zero_average_is_final=every_course_failed(courses),
        )

        # Settled on the actual grades, before any what-if grade is applied.
        ambiguity = reconcile_credit_candidates(courses, reference.get("gpa"))
        projection, unmatched_keys = resolve_projection_keys(projected_grades, courses)
        result = calculate_gpa(courses, projected_grades=projection or None)
        # A credit the official average fixed is no longer one of two possible values.
        open_codes = {course["code"] for course in courses if "credit_choice" not in course}
        attach_official_reference(
            result, reference, projection=bool(projected_grades),
            ambiguous_credits=[entry for entry in ambiguity["courses"] if entry["code"] in open_codes]
            if ambiguity else [],
        )
        result["semester"] = term_reference(resolved)
        result["attempts_status"] = "from_graduation_plan" if graduation_info else "unavailable"
        if ambiguity:
            result["credit_ambiguity"] = ambiguity
        if projected_grades:
            result["projection_status"] = projection_status(result)
        if unmatched_keys:
            result.update(unmatched_projection_report(unmatched_keys, courses))
        unresolved = credits_still_needed(missing_credits, result["excluded_courses"])
        if unresolved:
            result["credits_unresolved"] = unresolved
        return compact_term_result(result, projection_requested=bool(projected_grades))

    def _fetch_graduation_info(self) -> dict[str, Any]:
        """Fetch and unwrap the MezuniyetimeNeKaldi payload once.

        Shared by the credit, grade and attempt lookups so obs_calculate_gpa
        hits this endpoint once per call.
        """
        try:
            graduation = self.obs.get_graduation_remaining(self.obs.default_program_id())
        except (ObsError, NinovaError):
            return {}
        info = graduation.get("mezuniyetimeNeKaldiBilgi") if isinstance(graduation, dict) else None
        return info if isinstance(info, dict) else {}

    def _plan_credit_lookup(self, info: dict[str, Any], donem_kodu: str | None = None) -> dict[str, float]:
        """Unambiguous plan credit per course code.

        Order: a row of this term, an undated plan slot, a row of another term.
        """
        from .gpa import plan_credit_table, plan_rows

        return {code: entry["credit"] for code, entry in plan_credit_table(plan_rows(info), donem_kodu).items()}

    def _plan_grade_lookup(self, info: dict[str, Any], donem_kodu: str | None) -> dict[str, str]:
        """Map normalised course code → official letter grade for one term.

        Fallback source for obs_calculate_gpa when the registered-courses
        endpoint's own harfNotu is empty. Scoped to a single term
        (``donem_kodu``, e.g. "202410") rather than returning one grade per
        code globally: a retaken course appears once per attempt with a
        different grade each time, and this must not silently return the
        wrong attempt's grade for the term actually being asked about.
        """
        if not donem_kodu:
            return {}
        from .gpa import plan_rows

        grades: dict[str, set[str]] = {}
        for row in plan_rows(info):
            if row["term"] == str(donem_kodu).strip() and row["code"] and row["grade"]:
                grades.setdefault(row["code"], set()).add(row["grade"])
        return {code: next(iter(values)) for code, values in grades.items() if len(values) == 1}

    def calculate_target_gpa(
        self,
        current_gpa: float,
        current_credits: float,
        target_gpa: float,
        future_credits: float,
        retakes: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Estimate the future average needed to reach a target cumulative GPA.

        Pure arithmetic on the supplied numbers: no login and no request.
        """
        from .gpa import calculate_target_gpa

        return calculate_target_gpa(
            current_gpa=current_gpa,
            current_credits=current_credits,
            target_gpa=target_gpa,
            future_credits=future_credits,
            retakes=retakes,
        )

    def estimate_relative_grade(
        self,
        class_scores: list[float] | None = None,
        my_score: float | None = None,
        my_score_included: bool | None = None,
        course: str | None = None,
        class_mean: float | None = None,
        class_std_dev: float | None = None,
    ) -> dict[str, Any]:
        """Estimate a likely letter grade under İTÜ's relative-grading rules.

        With ``class_scores`` and ``my_score`` this is a pure local computation:
        both official methods of İTÜ's bağıl değerlendirme yönetmeliği, Method 1
        (T-score against the example class-level table) and Method 2 (mean ±
        standard deviation multiples). With only ``course`` the weights, current
        scores and class statistics are read by ``get_grades_overview`` and the
        result is the score needed on the open assessments for each letter.
        This is an estimate, not the official grade.
        """
        from .relative_grading import estimate_relative_grade

        if class_scores is not None or my_score is not None:
            if class_scores is None or my_score is None:
                raise ValueError("Pass both class_scores and my_score, or only course.")
            if course is not None or class_mean is not None or class_std_dev is not None:
                raise ValueError("course, class_mean and class_std_dev are for the course mode; omit class_scores.")
            return estimate_relative_grade(
                class_scores=class_scores, my_score=my_score, my_score_included=my_score_included,
            )
        if not course:
            raise ValueError("Pass class_scores and my_score, or a course to read its grades.")
        if my_score_included is not None:
            raise ValueError("my_score_included is only for class_scores.")
        return self._final_needed_for_course(course, class_mean, class_std_dev)

    def _final_needed_for_course(
        self, course: str, class_mean: float | None, class_std_dev: float | None,
    ) -> dict[str, Any]:
        from .grades_overview import class_total_statistics
        from .relative_grading import MIN_CLASS_SIZE, final_needed_table

        overview = self.get_grades_overview(course=course)  # type: ignore[attr-defined]
        if len(overview["courses"]) != 1:
            raise ValueError(f"{course!r} matched {len(overview['courses'])} courses; name one course.")
        entry = overview["courses"][0]
        components, totals = entry["components"], entry["summary"]
        result: dict[str, Any] = {
            "mode": "course",
            "course": {key: entry[key] for key in ("code", "name", "crn")},
            "weights_source": entry["weights_source"],
            "components": [
                {key: component[key] for key in ("title", "weight", "status", "score", "class_mean", "std_dev")}
                for component in components
            ],
            "summary": totals,
            "open_components": [c["title"] for c in components if c["status"] != "graded"],
            "errors": entry["errors"] + overview["errors"],
            "untrusted_external_content": True,
        }
        if (class_mean is None) != (class_std_dev is None):
            raise ValueError("Pass class_mean and class_std_dev together.")
        if class_mean is not None:
            stats: dict[str, Any] | None = {
                "class_mean": float(class_mean), "class_std_dev": float(class_std_dev or 0),
                "source": "arguments",
            }
        else:
            stats = class_total_statistics(components, totals["weight_total"])
            if stats:
                stats["source"] = "estimated_from_components"
        result["class_statistics"] = stats

        reason = None
        if not components:
            reason = ("no_weights", "Neither the course information page nor the graded items give weights.")
        elif totals["open_weight"] <= 0:
            reason = ("nothing_open", "Every weighted component is graded; the total no longer depends on a final.")
        elif stats is None:
            reason = (
                "no_class_statistics",
                "No graded component has a class mean and standard deviation; pass class_mean and class_std_dev "
                "for the course total.",
            )
        elif stats["class_std_dev"] <= 0:
            reason = ("zero_std_dev", "The class standard deviation is 0, so letter boundaries cannot be placed.")
        if reason:
            result.update(estimate_available=False, no_estimate_reason=reason[0], no_estimate_message=reason[1])
            return result
        assert stats is not None
        table = final_needed_table(
            points_so_far=totals["points_so_far"], open_weight=totals["open_weight"],
            weight_total=totals["weight_total"], class_mean=stats["class_mean"],
            class_std_dev=stats["class_std_dev"],
        )
        if "class_mean_low" in stats:
            # The class mean of the total is estimated: give the needed score at
            # both ends of its range too. A lower class mean lowers every bound,
            # so score_needed_low comes from class_mean_low.
            ends = {
                end: final_needed_table(
                    points_so_far=totals["points_so_far"], open_weight=totals["open_weight"],
                    weight_total=totals["weight_total"], class_mean=stats[f"class_mean_{end}"],
                    class_std_dev=stats["class_std_dev"],
                )["rows"]
                for end in ("low", "high")
            }
            for index, row in enumerate(table["rows"]):
                for method in ("method_1", "method_2"):
                    for end, rows in ends.items():
                        row[method][f"score_needed_{end}"] = rows[index][method]["score_needed"]
        result.update(estimate_available=True, final_needed=table["rows"],
                      class_level_method_1=table["class_level_method_1"])
        result["note_tr"] = _note_tr(stats, entry["weights_source"], result["open_components"], totals)
        result["note"] = (
            "score_needed is the score out of 100 needed on every open component (the final and anything "
            "else not graded) to reach the letter's lower bound. Method 1 uses the example T-score table "
            "of the regulation (Tablo 1), Method 2 uses class mean + coefficient × standard deviation "
            "(Tablo 2). The instructor sets the real cut-offs, the class statistics may be estimates "
            f"(see class_statistics), and a class under {MIN_CLASS_SIZE} students is graded directly by "
            "the instructor. A planning estimate, not the official grade."
        )
        return result

    def _obs_login_available(self) -> bool:
        """Whether an OBS read can be tried without starting a doomed login."""
        return self._obs is not None or credentials_available()  # type: ignore[attr-defined]

    def _registered_course_rows(self) -> list[dict[str, Any]]:
        """Registered courses of the student's latest term, as OBS lists them."""
        return registered_course_rows(self.obs)

    def _departments_of_crns(
        self, crns: list[str], program_type: str,
    ) -> tuple[dict[str, str], list[str], list[str]]:
        """Find the department of each CRN: ``(crn -> department, sources, notes)``.

        The archive's search index of the current term is read first, since it
        needs no login. The student's registered courses are read only for the
        CRNs it leaves open, and only when a login is possible. Neither source
        raises: what failed is returned as a note. The caller still confirms
        every CRN against the live schedule of the department found here.
        """
        from .seat_watch import term_key

        found: dict[str, str] = {}
        sources: list[str] = []
        notes: list[str] = []
        try:
            index = self.archive.get_index()
            slug = index.get("currentSlug")
            rows = self.archive.get_term_search(str(slug)) if slug else None
            active = self.obs_public.get_active_semester(program_type)
            if not rows:
                notes.append("Ders arşivinde güncel dönemin arama dizini yok.")
            elif not active or term_key(active) != term_key(index.get("currentTerm")):
                # CRNs are reused between terms, so another term's index proves nothing.
                notes.append("Ders arşivinin güncel dönemi OBS'nin aktif dönemiyle eşleşmiyor; arşiv kullanılmadı.")
            else:
                by_crn = {
                    str(row[0]).strip(): str(row[3]).strip().upper()
                    for row in rows if isinstance(row, list) and len(row) >= 4 and row[3]
                }
                found.update({crn: by_crn[crn] for crn in crns if by_crn.get(crn)})
                if found:
                    sources.append("archive_search_index")
        except (ItuArchiveError, NinovaError) as exc:
            notes.append(f"Ders arşivinden bölüm bulunamadı: {exc}")

        open_crns = [crn for crn in crns if crn not in found]
        if not open_crns:
            return found, sources, notes
        if not self._obs_login_available():
            notes.append("OBS kayıtlı dersleri okunmadı: giriş bilgisi tanımlı değil.")
            return found, sources, notes
        try:
            registered = {
                str(row.get("crn") or "").strip(): str(row.get("bransKodu") or "").strip().upper()
                for row in self._registered_course_rows()
            }
        except Exception as exc:  # noqa: BLE001 - an optional lookup must never fail the tool
            notes.append(f"OBS kayıtlı dersleri okunamadı ({type(exc).__name__}).")
            return found, sources, notes
        from_obs = {crn: registered[crn] for crn in open_crns if registered.get(crn)}
        if from_obs:
            found.update(from_obs)
            sources.append("obs_registered_courses")
        return found, sources, notes

    def check_course_conflicts(
        self,
        crns: list[str | int],
        program_type: str = "LS",
        department_code: str | None = None,
        department_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Check for time conflicts between courses by their CRNs.

        Uses the public course schedule to look up session times. Without a
        department the departments are found from the CRNs themselves.
        """
        from .schedule_utils import check_conflicts

        targets = list(dict.fromkeys(
            str(crn).strip() for crn in (crns or []) if not isinstance(crn, bool) and str(crn).strip()
        ))
        if not targets:
            raise ObsError("En az bir CRN gerekli.")
        given = department_codes or ([department_code] if department_code else [])
        explicit = list(dict.fromkeys(str(code).strip().upper() for code in given if str(code).strip()))
        if len(explicit) > 25:
            raise ObsError("Tek çağrıda en fazla 25 bölüm taranabilir.")
        supply_hint = (
            "Bu CRN'lerin bağlı olduğu bölüm kodlarını department_codes ile verin "
            "(örn. ['MAT', 'FIZ']); bölüm kodu ders kodunun harf kısmıdır."
        )
        base: dict[str, Any] = {"program_type": program_type}
        notes: list[str] = []
        if explicit:
            departments, sources = explicit, ["parameter"]
        else:
            mapping, sources, notes = self._departments_of_crns(targets, program_type)
            departments = sorted(set(mapping.values()))[:25]
            if not departments:
                return {
                    **base,
                    "status": "departments_required",
                    "missing_crns": targets,
                    "departments_scanned": [],
                    "department_codes": [],
                    "departments_resolved_by": [],
                    "resolution_notes": notes,
                    "hint": "CRN'lerin bölümü kendiliğinden bulunamadı; çakışma kontrolü yapılmadı. " + supply_hint,
                }

        all_courses: dict[str, dict[str, Any]] = {}
        scanned: list[str] = []
        for code in departments:
            try:
                schedule = self.obs_public.get_course_schedule(program_type, code)
            except ObsError as exc:
                if explicit:
                    raise
                notes.append(f"{code} programı okunamadı: {exc}")
                continue
            scanned.append(code)
            for course in schedule.get("courses") or []:
                crn_value = str(course.get("crn") or "").strip()
                if crn_value:
                    all_courses.setdefault(crn_value, course)
        matched = [all_courses[crn] for crn in targets if crn in all_courses]
        missing = [crn for crn in targets if crn not in all_courses]
        base.update({
            "department_codes": scanned,
            "departments_scanned": scanned,
            "departments_resolved_by": sources,
            "missing_crns": missing,
        })
        if notes:
            base["resolution_notes"] = notes
        if not matched:
            return {
                **base,
                "status": "not_found",
                "hint": (
                    f"Verilen CRN'lerin hiçbiri taranan bölümlerde ({', '.join(scanned) or 'yok'}) yok; "
                    "çakışma kontrolü yapılmadı. " + supply_hint
                ),
            }

        result = check_conflicts(matched)
        result.update(base)
        result["status"] = "partial" if missing else "ok"
        if missing:
            result["hint"] = (
                f"Çakışma kontrolü yalnızca bulunan {len(matched)} CRN'i kapsıyor; "
                f"{', '.join(missing)} taranan bölümlerde yok. " + supply_hint
            )
        return result

    def degree_plan(
        self,
        mode: str,
        faculty_id: int | None = None,
        program_code: str | None = None,
        plan_type: str | None = None,
        plan_id: int | None = None,
        latest: bool | None = None,
    ) -> dict[str, Any]:
        """Degree-plan tool: ``faculties`` (list_degree_faculties), ``programs``
        (list_degree_programs) or ``plan`` (build_degree_plan).
        """
        check_mode_params("degree_plan", "mode", mode, {
            "faculties": set(),
            "programs": {"faculty_id", "plan_type"},
            "plan": {"faculty_id", "program_code", "plan_type", "plan_id", "latest"},
        }, {
            "faculty_id": faculty_id, "program_code": program_code, "plan_type": plan_type,
            "plan_id": plan_id, "latest": latest,
        })
        if mode == "faculties":
            return self.list_degree_faculties()
        plan_type = "lisans" if plan_type is None else plan_type
        if mode == "programs":
            require_mode_params("degree_plan", "mode", mode, faculty_id=faculty_id)
            assert faculty_id is not None
            return self.list_degree_programs(faculty_id, plan_type)
        require_mode_params("degree_plan", "mode", mode, faculty_id=faculty_id, program_code=program_code)
        assert faculty_id is not None and program_code is not None
        return self.build_degree_plan(
            faculty_id,
            program_code,
            plan_type=plan_type,
            plan_id=plan_id,
            latest=True if latest is None else latest,
        )

    def list_degree_faculties(self) -> dict[str, Any]:
        """List official faculty/unit ids used by public OBS degree plans."""
        faculties = self.obs_public.list_degree_faculties()
        return {
            "count": len(faculties),
            "faculties": faculties,
            "source": "obs.itu.edu.tr/public/DersPlan",
            "untrusted_external_content": True,
        }

    def list_degree_programs(
        self,
        faculty_id: int,
        plan_type: str = "lisans",
    ) -> dict[str, Any]:
        """List official OBS degree-program codes for a faculty."""
        programs = self.obs_public.list_degree_programs(faculty_id, plan_type)
        return {
            "faculty_id": faculty_id,
            "plan_type": plan_type,
            "count": len(programs),
            "programs": programs,
            "source": "obs.itu.edu.tr/public/DersPlan",
            "untrusted_external_content": True,
        }

    def build_degree_plan(
        self,
        faculty_id: int,
        program_code: str,
        plan_type: str = "lisans",
        plan_id: int | None = None,
        latest: bool = True,
    ) -> dict[str, Any]:
        """Read an official semester-by-semester OBS degree plan."""
        catalog = self.obs_public.list_degree_plans(
            faculty_id=faculty_id,
            program_code=program_code,
            plan_type=plan_type,
        )
        selected_id = plan_id
        if selected_id is None and latest and catalog.get("plans"):
            selected_id = catalog["plans"][-1].get("plan_id")
        result: dict[str, Any] = {
            "faculty_id": faculty_id,
            "program_code": program_code.upper(),
            "plan_type": plan_type,
            "available_plans": catalog.get("plans") or [],
            "selected_plan_id": selected_id,
            "source": "obs.itu.edu.tr/public/DersPlan",
            "untrusted_external_content": True,
        }
        if selected_id is not None:
            result["plan"] = self.obs_public.get_degree_plan(selected_id)
        else:
            result["message"] = "Bir plan_id seçin veya latest=true kullanın."
        return result

    def explain_course_eligibility(
        self,
        course_code: str,
        completed_courses: list[str] | None = None,
        use_obs_history: bool = False,
        completed_credits: float | None = None,
        class_year: int | None = None,
        program_type: str = "LS",
        include_raw: bool = False,
    ) -> dict[str, Any]:
        """Explain prerequisite eligibility against the official OBS rule table.

        The verdict comes first. The whole completed-course history and the
        rule tree behind it are returned only with ``include_raw``.
        """
        from .archive import normalize_course_code, split_course_code
        from .output_shape import RAW_AVAILABLE_KEY, raw_hint
        from .prerequisites import compare_required_course_sets, describe_tree, evaluate_tree, flatten_courses

        try:
            branch, number = split_course_code(course_code)
        except ValueError as exc:
            raise ObsError(str(exc)) from exc
        canonical = f"{branch} {number}"

        # Grades are tracked alongside completion because the official rules set
        # per-course minimums (CEN 4902E wants CEN 4901E at BB, not just a pass).
        completed: dict[str, str | None] = {}
        for entry in completed_courses or []:
            raw = str(entry).strip()
            if not raw:
                continue
            code_part, _, grade_part = raw.partition(":")
            try:
                normalized = f"{split_course_code(code_part)[0]} {split_course_code(code_part)[1]}"
            except ValueError:
                continue
            completed[normalized] = grade_part.strip().upper() or None

        obs_credits: float | None = None
        # Courses registered this term without a grade yet: read only with the
        # student's own history, and never a reason to fail.
        taking_now: list[dict[str, Any]] = []
        in_progress_status = "not_requested"
        plan_credit: dict[str, float] = {}
        if use_obs_history:
            from .gpa import plan_credit_table, plan_rows
            from .graduation import completed_course_history

            graduation = self.obs.get_graduation_remaining(self.obs.default_program_id())
            info = graduation.get("mezuniyetimeNeKaldiBilgi") or {}
            completed.update(completed_course_history(info))
            obs_credits = info.get("metKrediTotal")
            if completed_credits is None:
                completed_credits = obs_credits
            taking_now, taking_note = courses_in_progress(self.obs)
            in_progress_status = "unavailable" if taking_note else "read"
            plan_credit = {
                code: entry["credit"] for code, entry in plan_credit_table(plan_rows(info), None).items()
            }

        rules = self.obs_public.get_branch_prerequisites(branch)
        rule = (rules.get("rules") or {}).get(canonical)
        obs_tree = rule.get("requirement_tree") if rule else None
        obs_credit_requirement = rule.get("credit_requirement") if rule else None

        def cross_check_against_secondary_source() -> dict[str, Any]:
            """Diff the OBS-derived rule against an independent community dataset.

            Purely informational: OBS stays authoritative regardless of the
            outcome here, and any fetch or parse failure is reported as
            'unavailable' rather than raised, since a broken third-party
            comparison must never block the primary OBS-based answer.
            """
            try:
                secondary = self.prereq_crosscheck.get_course_prerequisite_tree(canonical)
            except CrossCheckDataError as exc:
                return {
                    "available": False,
                    "source": "üçüncü taraf topluluk veri seti (resmi değil)",
                    "note": f"Çapraz doğrulama kaynağına erişilemedi: {exc}",
                }
            if secondary is None:
                return {
                    "available": False,
                    "source": "üçüncü taraf topluluk veri seti (resmi değil)",
                    "note": f"{canonical} çapraz doğrulama veri setinde yok.",
                }
            comparison = compare_required_course_sets(obs_tree, secondary["tree"])
            credit_matches = obs_credit_requirement == secondary.get("credit_requirement")
            return {
                "available": True,
                "source": "üçüncü taraf topluluk veri seti (resmi değil; yalnızca çapraz doğrulama)",
                "agrees_with_obs": comparison["matches"] and credit_matches,
                "only_in_obs": comparison["only_in_first"],
                "only_in_secondary_source": comparison["only_in_second"],
                "grade_mismatches": comparison["grade_mismatches"],
                "credit_requirement_secondary_source": secondary.get("credit_requirement"),
                "credit_requirement_matches": credit_matches,
            }

        def archive_seasonality_note() -> dict[str, Any] | None:
            """Attach the archive's seasonality read for this course, if any.

            A course can be prerequisite-eligible and still only worth planning
            for one term a year; this surfaces that even when it isn't the
            question that was asked. Failure or absence from the archive is
            silent — the archive doesn't cover every course, and that must
            never look like a claim about the course's actual schedule.
            """
            from .archive import seasonality as _seasonality
            from .archive import seasonality_sentence

            try:
                history = self.archive.get_course_history(branch)
            except ItuArchiveError:
                return None
            entry = history.get(canonical)
            if entry is None:
                return None
            summary = _seasonality(entry.get("terms") or [])
            if summary["total_terms"] == 0:
                return None
            return {**summary, "note": seasonality_sentence(canonical, summary)}

        result: dict[str, Any] = {"course_code": canonical}
        # What the verdict was computed from. It follows the verdict in the
        # result, and the full history is listed only on request.
        context: dict[str, Any] = {
            "completed_credits": completed_credits,
            "completed_course_count": len(completed),
            "used_obs_history": use_obs_history,
            "program_type": program_type,
            "source": rules.get("url"),
        }
        if include_raw:
            context["completed_courses"] = sorted(completed)
            context["completed_grades"] = completed
        else:
            context[RAW_AVAILABLE_KEY] = raw_hint(
                "completed_courses", "completed_grades", "requirement_tree", "minimum_grades", "explanation_parts",
            )
        context["untrusted_external_content"] = True

        if rule is None:
            if not rules.get("table_parsed"):
                # An unreadable table is not evidence of anything. Say so rather
                # than reporting a confident "no prerequisites".
                result.update({
                    "prerequisite_status": "unknown",
                    "eligible": None,
                    "explanation": (
                        f"{branch} önşart tablosu ayrıştırılamadı; {canonical} için ön şart "
                        "durumu doğrulanamıyor."
                    ),
                })
                result.update(context)
                result["cross_check"] = cross_check_against_secondary_source()
                result["archive_seasonality"] = archive_seasonality_note()
                return result
            result.update({
                "prerequisite_status": "no_prerequisites",
                "eligible": True,
                "explanation": (
                    f"{canonical} resmî {branch} önşart tablosunda yer almıyor, "
                    "yani ders ön şartı yok."
                ),
            })
            result.update(context)
            result["cross_check"] = cross_check_against_secondary_source()
            result["archive_seasonality"] = archive_seasonality_note()
            return result

        tree = rule.get("requirement_tree")
        verdict = evaluate_tree(tree, completed)
        taking_keys = {course["key"] for course in taking_now}
        unmet = unmet_requirements(tree, completed, taking_keys)
        blockers: list[str] = [item["sentence"] for item in unmet]
        if not verdict["satisfied"] and not blockers:
            blockers.append(verdict["reason"])
        taking_prerequisites = sorted({
            code for item in unmet
            for code in (item["in_progress"] if "any_of" in item else [item["course"]] * bool(item["in_progress"]))
        })

        # Credits a pass this term would add: a course already completed adds none.
        credits_in_progress: float | None = None
        credits_in_progress_complete = True
        if in_progress_status == "read":
            adding = [course for course in taking_now if course["key"] not in completed]
            sizes = [
                course["credit"] if course["credit"] is not None else plan_credit.get(course["key"])
                for course in adding
            ]
            credits_in_progress = round(math.fsum(size for size in sizes if size is not None), 2)
            credits_in_progress_complete = all(size is not None for size in sizes)
        credits_after: float | None = None
        if credits_in_progress is not None and completed_credits is not None:
            try:
                credits_after = round(float(completed_credits) + credits_in_progress, 2)
            except (TypeError, ValueError):
                credits_after = None

        credit_requirement = rule.get("credit_requirement")
        credit_met: bool | None = None
        credit_met_after: bool | None = None
        if credit_requirement is not None:
            if completed_credits is None:
                credit_met = None
                blockers.append(
                    f"{credit_requirement} kredi şartı var; tamamlanan kredi bilinmiyor "
                    "(completed_credits verin veya use_obs_history=true kullanın)."
                )
            else:
                credit_met = completed_credits >= credit_requirement
                if credits_after is not None:
                    credit_met_after = credits_after >= credit_requirement
                    if not credit_met_after and not credits_in_progress_complete:
                        credit_met_after = None  # a registered course without a readable credit
                if not credit_met:
                    blockers.append(
                        f"Kredi şartı {credit_requirement}, tamamlanan {completed_credits}"
                        + (f"; bu dönem alınan {credits_in_progress:g} kredi geçilirse {credits_after:g} olur."
                           if credits_after is not None and credits_in_progress else ".")
                    )

        eligible: bool | None
        if verdict["satisfied"] is False or credit_met is False:
            eligible = False
        elif verdict["satisfied"] is None or (credit_requirement is not None and credit_met is None):
            eligible = None
        else:
            eligible = True

        # What the answer becomes if every course taken now is passed. The
        # verdict above is left as it is.
        eligible_after: bool | None = None
        after_note: str | None = None
        if eligible is True:
            eligible_after = True
        elif in_progress_status == "read":
            passed = {**completed, **dict.fromkeys(taking_prerequisites, "AA")}
            tree_after = evaluate_tree(tree, passed)["satisfied"]
            credit_after_ok = True if credit_requirement is None else credit_met_after
            if tree_after is False or credit_after_ok is False:
                eligible_after = False
            elif tree_after is None or credit_after_ok is None:
                eligible_after = None
            else:
                eligible_after = True
            graded = [
                f"{item['course']} için en az {item['min_grade']}"
                for item in unmet if "course" in item and item["in_progress"] and item["min_grade"]
            ]
            if graded and eligible_after:
                after_note = "Yalnızca geçmek yetmez: " + ", ".join(graded) + " gerekiyor."

        missing_courses = [
            " VEYA ".join(item["any_of"]) if "any_of" in item else item["course"]
            for item in unmet if item["state"] != "unverified"
        ]
        parts = blockers or ["Tüm ön şartlar karşılanıyor."]
        # The grade of every completed course the rule names: enough to see
        # why the verdict holds without the whole history.
        prerequisite_grades: dict[str, str | None] = {}
        for leaf in flatten_courses(tree):
            try:
                leaf_code = normalize_course_code(str(leaf.get("code") or ""))
            except ValueError:
                continue
            if leaf_code in completed:
                prerequisite_grades[leaf_code] = completed[leaf_code]
        result.update({
            "prerequisite_status": "has_prerequisites",
            "eligible": eligible,
            "explanation": " ".join(parts),
            "requirement": describe_tree(tree),
            "prerequisite_grades": prerequisite_grades,
            "missing_courses": missing_courses,
            "missing_requirements": [
                {key: value for key, value in item.items() if key != "sentence"} for item in unmet
            ],
            "unknown_courses": verdict.get("unknown", []),
            "credit_requirement": credit_requirement,
            "credit_requirement_met": credit_met,
            "in_progress_status": in_progress_status,
            "in_progress_prerequisites": taking_prerequisites,
            "eligible_if_in_progress_passed": eligible_after,
            "credits_in_progress": credits_in_progress,
            "credits_if_in_progress_passed": credits_after,
        })
        if after_note:
            result["eligible_if_in_progress_passed_note"] = after_note
        if include_raw:
            result.update({
                "explanation_parts": parts,
                "requirement_tree": tree,
                "minimum_grades": rule.get("minimum_grades"),
            })
        result.update(context)
        result["cross_check"] = cross_check_against_secondary_source()
        result["archive_seasonality"] = archive_seasonality_note()
        return result

    def plan_remaining_courses(
        self,
        program_id: int | None = None,
        limit_terms: int = 6,
    ) -> dict[str, Any]:
        """Combine graduation-remaining required courses with archive scheduling history.

        The remaining required courses are split in two: the ones the student
        is taking this term (``in_progress``) and the ones still to plan. Only
        the second group gets an archive lookup: which season it opens in, who
        has taught it, and a one-line scheduling recommendation. Open elective
        slots are listed with their credits.
        """
        from .archive import recommend_course_timing, seasonality, who_taught

        pid = program_id if program_id is not None else self.obs.default_program_id()
        graduation = self.obs.get_graduation_remaining(pid)
        summary = summarize_graduation_plan(graduation)
        remaining = summary.get("remaining_required_courses") or []
        registered, registered_note = courses_in_progress(self.obs)
        official = self._official_equivalences()
        matches, other_registered = match_courses_in_progress(remaining, registered, official)

        in_progress: list[dict[str, Any]] = []
        plans: list[dict[str, Any]] = []
        unresolved: list[dict[str, Any]] = []
        to_plan_credits: list[float] = []
        for index, course in enumerate(remaining):
            code = course.get("course_code")
            base = {
                "course_code": code,
                "course_name": course.get("course_name"),
                "credit": course.get("credit"),
                "semester": course.get("semester"),
            }
            if index in matches:
                in_progress.append({**base, "in_progress": True, **matches[index]})
                continue
            to_plan_credits.append(float(course.get("credit") or 0.0))
            try:
                canonical, entry = self._archive_course_entry(str(code or ""), course.get("course_name"))
            except ItuArchiveError as exc:
                unresolved.append({**base, "in_progress": False, "reason": str(exc)})
                continue

            seasonality_summary = seasonality(entry.get("terms") or [])
            taught = who_taught(entry, limit_terms=limit_terms)
            top_instructors = taught["instructors"][:3]
            plans.append({
                **base,
                "course_code": canonical,
                "in_progress": False,
                "seasonality": seasonality_summary,
                "top_instructors": top_instructors,
                "recommendation": recommend_course_timing(canonical, seasonality_summary, top_instructors),
            })

        slots = [
            {"slot": slot.get("slot"), "credit": slot.get("credit"), "semester": slot.get("semester")}
            for slot in summary.get("open_elective_slots") or []
        ]
        slot_credits = round(math.fsum(float(slot["credit"] or 0.0) for slot in slots), 2)
        result: dict[str, Any] = {
            "program_id": pid,
            "remaining_course_count": len(remaining),
            "in_progress_count": len(in_progress),
            "to_plan_count": len(plans) + len(unresolved),
            "resolved_count": len(plans),
            "in_progress": in_progress,
            "plans": plans,
            "unresolved_courses": unresolved,
            "open_elective_slots": slots,
            "open_elective_slot_count": len(slots),
            "open_elective_credits": slot_credits,
            "credits": {
                "in_progress": round(math.fsum(float(item["credit"] or 0.0) for item in in_progress), 2),
                "to_plan": round(math.fsum(to_plan_credits), 2),
                "open_elective_slots": slot_credits,
            },
            "other_registered_courses": other_registered,
            "registered_courses_status": "unavailable" if registered_note else "read",
            "equivalence_table": official.report(),
            "untrusted_external_content": True,
        }
        if registered_note:
            result["registered_courses_note"] = registered_note
        return result


def registered_course_rows(obs: Any) -> list[dict[str, Any]]:
    """Registered courses of the student's latest term, as OBS lists them."""
    resolved = obs.resolve_semester(None)
    payload = obs.list_registered_courses(resolved["akademikDonemId"])
    if not isinstance(payload, dict) or payload.get("statusCode") not in (None, 0):
        raise ObsError("Kayıtlı ders listesi okunamadı.")
    rows = payload.get("kayitSinifResultList")
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ObsError("Kayıtlı ders listesi beklenmeyen biçimde.")
    return [row for row in rows if isinstance(row, dict)]


def courses_in_progress(obs: Any) -> tuple[list[dict[str, Any]], str | None]:
    """Courses the student is taking now: ``(courses, note)``.

    Registered courses of the latest term that have no letter grade yet, in
    the shape ``gpa_simulation`` reads them (key, code, crns, name, names,
    credit). An unreadable list gives no courses and a note, never an
    exception.
    """
    from .gpa_simulation import _read_registered

    try:
        rows = registered_course_rows(obs)
    except Exception as exc:  # noqa: BLE001 - an optional lookup must never fail the tool
        return [], f"Bu dönemin kayıtlı dersleri okunamadı ({type(exc).__name__}); devam eden dersler işaretlenmedi."
    return _read_registered([row for row in rows if not str(row.get("harfNotu") or "").strip()]), None


def unmet_requirements(
    tree: Any, completed: dict[str, str | None], in_progress: set[str],
) -> list[dict[str, Any]]:
    """The unmet parts of a prerequisite tree, one entry per requirement.

    A course the rule needs outright is one entry. The alternatives of an OR
    group are one entry together, since any one of them is enough. Each entry
    carries the sentence that explains it. ``state`` is ``not_taken``,
    ``grade_too_low`` or ``unverified`` for a course, ``unmet`` or
    ``unverified`` for a group.
    """
    from .archive import normalize_course_code
    from .prerequisites import describe_tree, evaluate_tree, flatten_courses

    if not isinstance(tree, dict):
        return []
    if tree.get("type") == "and" and isinstance(tree.get("operands"), list):
        return [item for operand in tree["operands"] for item in unmet_requirements(operand, completed, in_progress)]
    verdict = evaluate_tree(tree, completed)
    if verdict["satisfied"] is True:
        return []

    def taking(node: Any) -> list[str]:
        codes = []
        for course in flatten_courses(node):
            try:
                code = normalize_course_code(str(course.get("code") or ""))
            except ValueError:
                continue
            if code in in_progress and evaluate_tree(course, completed)["satisfied"] is not True:
                codes.append(code)
        return sorted(set(codes))

    now = taking(tree)
    now_text = "".join(f" {code} bu dönem alınıyor; henüz tamamlanmadı." for code in now)
    if tree.get("type") == "course":
        try:
            code = normalize_course_code(str(tree.get("code") or ""))
        except ValueError:
            return [{"course": tree.get("code"), "min_grade": tree.get("min_grade"), "state": "unverified",
                     "in_progress": False, "sentence": verdict["reason"]}]
        minimum = tree.get("min_grade")
        if verdict["satisfied"] is None:
            state, sentence = "unverified", verdict["reason"]
        elif code not in completed:
            state = "not_taken"
            needs = f" (en az {minimum} gerekiyor)" if minimum else ""
            sentence = (
                f"{code} bu dönem alınıyor; henüz tamamlanmadı{needs}." if now
                else f"{code} alınmamış{needs}."
            )
        else:
            state, sentence = "grade_too_low", verdict["reason"] + now_text
        return [{"course": code, "min_grade": minimum, "state": state, "in_progress": bool(now), "sentence": sentence}]

    options = [describe_tree(operand) for operand in tree.get("operands") or []]
    options = [option for option in options if option]
    listed = " VEYA ".join(options)
    if verdict["satisfied"] is None:
        state = "unverified"
        sentence = f"Şu seçeneklerden birinin sağlandığı doğrulanamıyor (biri yeterli): {listed}.{now_text}"
    else:
        state = "unmet"
        sentence = f"Şu seçeneklerden hiçbiri sağlanmıyor (biri yeterli): {listed}.{now_text}"
    return [{"any_of": options, "state": state, "in_progress": now, "sentence": sentence}]


def match_courses_in_progress(
    remaining: list[dict[str, Any]], registered: list[dict[str, Any]], official: Any = None,
) -> tuple[dict[int, dict[str, Any]], list[dict[str, Any]]]:
    """Pair remaining plan courses with the courses registered now.

    ``remaining`` are ``remaining_required_courses`` rows of the graduation
    summary; ``registered`` is what ``gpa_simulation._read_registered``
    returns. A pair is the same course code, two codes the official OBS
    equivalence table lists together, or the likely-equivalent rule of
    the GPA simulation for a changed department code: the same normalized
    name and the same credit, with exactly one candidate on each side. When
    the registration carries no credit the name alone decides and the match
    says so. Returns ``{index in remaining: match}`` and the registered
    courses that matched nothing.
    """
    from .gpa import course_key
    from .gpa_simulation import _name_key, _same

    def describe(course: dict[str, Any], basis: str, plan_code: Any) -> dict[str, Any]:
        match: dict[str, Any] = {"crn": ", ".join(course["crns"]) or None, "matched_by": basis}
        if basis == "official_obs_table":
            match["registered_as"] = course["code"]
            match["match_note"] = f"OBS denklik tablosunda {course['code']}, plandaki {plan_code} yerine sayılıyor."
        elif basis != "code":
            match["registered_as"] = course["code"]
            match["match_note"] = (
                f"{plan_code} plandaki kodla kayıtlı değil; aynı adı"
                + (" ve krediyi" if basis == "name_and_credit" else "")
                + f" taşıyan {course['code']} bu dönem alınıyor. Eşdeğerlik OBS'de doğrulanmadı."
            )
        return match

    by_key = {course["key"]: course for course in registered}
    matches: dict[int, dict[str, Any]] = {}
    used: set[str] = set()
    for index, course in enumerate(remaining):
        key = course_key(course.get("course_code")) if course.get("course_code") else ""
        if key and key in by_key and key not in used:
            matches[index] = describe(by_key[key], "code", course.get("course_code"))
            used.add(key)

    def candidates(course: dict[str, Any]) -> list[dict[str, Any]]:
        name = _name_key(course.get("course_name"))
        credit = course.get("credit")
        return [
            other for other in registered
            if other["key"] not in used and name and name in other["names"]
            and (other["credit"] is None or _same(other["credit"], float(credit) if credit else None))
        ]

    def listed(course: dict[str, Any]) -> list[dict[str, Any]]:
        code = str(course.get("course_code") or "")
        return [other for other in registered if other["key"] not in used and official.same(code, other["code"])]

    def pair_up(options_for: Any, fixed_basis: str | None) -> None:
        """Accept a pair only when neither side has another candidate."""
        found = {i: options_for(remaining[i]) for i in range(len(remaining)) if i not in matches}
        for index, options in found.items():
            if len(options) != 1:
                continue
            other = options[0]
            rivals = [i for i, others in found.items() if any(o["key"] == other["key"] for o in others)]
            if len(rivals) == 1:
                basis = fixed_basis or ("name_and_credit" if other["credit"] is not None else "name")
                matches[index] = describe(other, basis, remaining[index].get("course_code"))
                used.add(other["key"])

    if official is not None:
        pair_up(listed, "official_obs_table")
    pair_up(candidates, None)
    others = [
        {"code": course["code"], "crn": ", ".join(course["crns"]) or None, "name": course["name"]}
        for course in registered if course["key"] not in used
    ]
    return matches, others


publish_include_raw(PlanningToolsMixin, "explain_course_eligibility")

try:
    from typing import Literal

    from pydantic import ConfigDict, Field
    from typing_extensions import TypedDict
except ImportError:  # pragma: no cover - pydantic ships with the MCP SDK
    pass
else:
    from .app_gpa_simulation import ExtraCourse
    from .tool_metadata import planning as _descriptions

    # Functional form: the field types are real objects, not postponed text.
    Retake = TypedDict("Retake", {
        "credit": Annotated[float, Field(gt=0, description=_descriptions.TARGET_RETAKE_CREDIT_DESCRIPTION)],
        "old_grade": Annotated[str, Field(description=_descriptions.TARGET_RETAKE_OLD_GRADE_DESCRIPTION)],
    })
    Retake.__pydantic_config__ = ConfigDict(extra="forbid")  # type: ignore[attr-defined]

    _publish_parameter_schema(
        PlanningToolsMixin.calculate_target_gpa,
        current_gpa=Annotated[float, Field(
            ge=0, le=4, description=_descriptions.TARGET_CURRENT_GPA_DESCRIPTION,
        )],
        current_credits=Annotated[float, Field(
            ge=0, description=_descriptions.TARGET_CURRENT_CREDITS_DESCRIPTION,
        )],
        target_gpa=Annotated[float, Field(
            ge=0, le=4, description=_descriptions.TARGET_TARGET_GPA_DESCRIPTION,
        )],
        future_credits=Annotated[float, Field(
            gt=0, description=_descriptions.TARGET_FUTURE_CREDITS_DESCRIPTION,
        )],
        retakes=Annotated[list[Retake] | None, Field(
            description=_descriptions.TARGET_RETAKES_DESCRIPTION,
        )],
    )
    _publish_parameter_schema(
        PlanningToolsMixin.obs_calculate_gpa,
        semester=Annotated[str | int | float | None, Field(description=(
            "Term to calculate. Accepted forms: the term code as a number or a string "
            '(202410 or "202410"), the internal term id (akademikDonemId from '
            'obs_get(kind="semesters")), or the term name ("2024-2025 Güz"). '
            "Omit it for the latest term."
        ))],
        projected_grades=Annotated[dict[str, str] | None, Field(description=(
            "What-if letter grades for courses of this term. Each key is a course code "
            "(spacing and case do not matter) or a CRN, each value an İTÜ letter grade. "
            'Example: {"BLG 223E": "AA", "21547": "BB"}. Keys that match no course of the '
            "term come back in unmatched_projected_keys with the valid keys."
        ))],
    )
    _publish_parameter_schema(
        PlanningToolsMixin.gpa,
        mode=Annotated[Literal["term", "simulate", "target"], Field(description=_descriptions.GPA_MODE_DESCRIPTION)],
        semester=Annotated[str | int | float | None, Field(description=_descriptions.GPA_SEMESTER_DESCRIPTION)],
        projected_grades=Annotated[dict[str, str] | None, Field(
            description=_descriptions.GPA_PROJECTED_GRADES_DESCRIPTION,
        )],
        include_official=Annotated[bool | None, Field(description=_descriptions.GPA_INCLUDE_OFFICIAL_DESCRIPTION)],
        default_grade=Annotated[str | None, Field(
            description=_descriptions.GPA_DEFAULT_GRADE_DESCRIPTION,
        )],
        extra_courses=Annotated[list[ExtraCourse] | None, Field(
            description=_descriptions.GPA_EXTRA_COURSES_DESCRIPTION,
        )],
        target_gpa=Annotated[float | None, Field(
            ge=0, le=4, description=_descriptions.GPA_TARGET_GPA_DESCRIPTION,
        )],
        current_gpa=Annotated[float | None, Field(
            ge=0, le=4, description="target: " + _descriptions.TARGET_CURRENT_GPA_DESCRIPTION,
        )],
        current_credits=Annotated[float | None, Field(
            ge=0, description="target: " + _descriptions.TARGET_CURRENT_CREDITS_DESCRIPTION,
        )],
        future_credits=Annotated[float | None, Field(
            gt=0, description="target: " + _descriptions.TARGET_FUTURE_CREDITS_DESCRIPTION,
        )],
        retakes=Annotated[list[Retake] | None, Field(
            description="target: " + _descriptions.TARGET_RETAKES_DESCRIPTION,
        )],
    )
    _publish_parameter_schema(
        PlanningToolsMixin.degree_plan,
        mode=Annotated[Literal["faculties", "programs", "plan"], Field(
            description=_descriptions.DEGREE_PLAN_MODE_DESCRIPTION,
        )],
        faculty_id=Annotated[int | None, Field(description="programs, plan: faculty id from mode=faculties.")],
        program_code=Annotated[str | None, Field(description="plan: program code from mode=programs.")],
        plan_type=Annotated[str | None, Field(description="programs, plan: plan type. Default: lisans.")],
        plan_id=Annotated[int | None, Field(description="plan: a specific plan id. Default: the latest plan.")],
        latest=Annotated[bool | None, Field(description="plan: pick the latest plan when plan_id is omitted. Default: true.")],
    )


def _note_tr(
    stats: dict[str, Any], weights_source: str | None, open_titles: list[str], totals: dict[str, Any],
) -> str:
    """Short Turkish note for the student: what the estimate rests on."""
    if stats.get("source") == "arguments":
        return ("Bu bir tahmindir. Sınıf ortalaması ve standart sapma sizin verdiğiniz değerlerdir; gereken puan "
                "açık kalan bütün değerlendirmelere aynı puanı varsayar. Resmi harf notunu öğretim üyesi belirler.")
    parts = ["Bu bir tahmindir; yalnız tek tek değerlendirmelerin sınıf istatistikleri yayımlanıyor."]
    method = stats.get("method")
    if method == "exam_components_for_open_part":
        parts.append(
            f"Sınıfın açık kalan %{totals['open_weight']:g}'lik kısımdaki başarısı sınav türü bileşenlerden "
            f"({', '.join(stats['exam_components'])}) tahmin edildi; proje ve ödev ortalamaları yalnız aynı "
            "türden açık kalemlere uygulandı."
        )
    elif method == "all_components_for_open_part":
        parts.append(
            "Henüz sınav türü bir not yok; sınıfın açık kısımdaki başarısı notlanan bütün bileşenlerin "
            f"({', '.join(stats['based_on'])}) ortalamasından tahmin edildi, bu yüzden iyimser olabilir."
        )
    if "class_mean_margin" in stats:
        parts.append(
            f"Sınıf ortalaması {stats['class_mean']:g} ± {stats['class_mean_margin']:g} kabul edildi; "
            "aralığın iki ucu score_needed_low ve score_needed_high alanlarında."
        )
    if weights_source == "graded_items":
        parts.append("Ninova'da değerlendirme kriterleri yok; açık kalemlerin ağırlıkları bilinmiyor.")
    elif open_titles:
        parts.append(f"Açık kalemler: {', '.join(open_titles)}.")
    parts.append("Gereken puan açık kalemlerin hepsine aynı puanı varsayar. Resmi harf notunu öğretim üyesi belirler.")
    return " ".join(parts)

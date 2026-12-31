"""Algorithme d'affectation automatique.

Ce fichier ne dépend pas d'Odoo : il reçoit des données simples et renvoie une
proposition. Méthode « gloutonne » : on place les examens les plus difficiles
d'abord (les plus gros effectifs), chacun sur le meilleur créneau possible.
"""


def overlaps(start, end, periods):
    """Vrai si [start, end] chevauche une des périodes."""
    return any(start < p_end and end > p_start for p_start, p_end in periods)


def choose_rooms(exam, rooms, start, end):
    """Plus petite salle suffisante, sinon plusieurs salles. None si impossible."""
    free = [
        (data['capacity'], room_id) for room_id, data in rooms.items()
        if not overlaps(start, end, data['busy'])
        and (not exam['room_type'] or data['type'] == exam['room_type'])
    ]
    free.sort()
    chosen, remaining = [], exam['count']
    while remaining > 0:
        if not free:
            return None
        # Première salle qui suffit (liste triée), sinon la plus grande
        room = next((r for r in free if r[0] >= remaining), free[-1])
        free.remove(room)
        count = min(room[0], remaining)
        chosen.append((room[1], count, []))
        remaining -= count
    return chosen


def choose_supervisors(exam, room_list, supervisors, start, end, minimum, rest, day):
    """Complète chaque salle jusqu'au minimum. Renvoie (salles, nombre manquant)."""
    used = {sup_id for _room, _count, sup_ids in room_list for sup_id in sup_ids}
    candidates = [
        sup_id for sup_id, data in supervisors.items()
        if sup_id not in used
        and sup_id not in exam['excluded']
        and not overlaps(start, end, data['off'])
        # Le temps de repos élargit la période à tester
        and not overlaps(start - rest, end + rest, data['duties'])
        and data['days'][day] < data['max_day']
        and data['load'] < data['max_session']
    ]
    # Équilibre : celui qui a le moins de surveillances passe en premier
    candidates.sort(key=lambda s: (supervisors[s]['load'], supervisors[s]['days'][day], s))
    result, missing = [], 0
    for room_id, count, sup_ids in room_list:
        sup_ids = list(sup_ids)
        while len(sup_ids) < minimum and candidates:
            sup_ids.append(candidates.pop(0))
        missing += max(0, minimum - len(sup_ids))
        result.append((room_id, count, sup_ids))
    return result, missing


def plan_exams(exams, rooms, supervisors, slots, group_busy, min_supervisors, rest, day_of):
    """Renvoie ({exam_id: {'slot_id', 'start', 'rooms'}}, [messages])."""
    results, messages = {}, []

    def reserve_supervisor(sup_id, start, end):
        data = supervisors.get(sup_id)
        if data:
            data['duties'].append((start, end))
            data['days'][day_of(start)] += 1
            data['load'] += 1

    # 1. Les examens à date fixe réservent d'abord ce qu'ils ont déjà.
    for exam in exams:
        if exam['start']:
            period = (exam['start'], exam['start'] + exam['duration'])
            for group in exam['groups']:
                group_busy.setdefault(group, []).append(period)
            for room_id, _count, sup_ids in exam['kept_rooms']:
                if room_id in rooms:
                    rooms[room_id]['busy'].append(period)
                for sup_id in sup_ids:
                    reserve_supervisor(sup_id, *period)

    # 2. Ordre : dates fixes, puis effectifs décroissants.
    ordered = sorted(exams, key=lambda e: (
        not e['kept_rooms'], e['start'] is None, -e['count'], e['id'],
    ))
    for exam in ordered:
        if exam['count'] <= 0:
            messages.append("%s : effectif nul, examen ignoré." % exam['name'])
            continue
        if exam['start']:
            candidates = [(False, exam['start'])]
        else:
            candidates = [
                (slot_id, start) for slot_id, start, end in slots
                if end - start >= exam['duration']
            ]
            if not candidates:
                messages.append("%s : aucun créneau assez long." % exam['name'])
                continue

        best, groups_free = None, False
        for index, (slot_id, start) in enumerate(candidates):
            end, day = start + exam['duration'], day_of(start)
            periods = [p for group in exam['groups'] for p in group_busy.get(group, [])]
            if not exam['start'] and overlaps(start, end, periods):
                continue
            groups_free = True
            room_list = exam['kept_rooms'] or choose_rooms(exam, rooms, start, end)
            if not room_list:
                continue
            room_list, missing = choose_supervisors(
                exam, room_list, supervisors, start, end, min_supervisors, rest, day,
            )
            # Note du créneau : surveillants manquants, puis autres examens
            # du groupe le même jour, puis ordre chronologique.
            same_day = sum(day_of(p_start) == day for p_start, _p_end in periods)
            score = (missing, same_day, index)
            if best is None or score < best[0]:
                best = (score, slot_id, start, end, room_list)

        if best is None:
            messages.append("%s : %s." % (
                exam['name'],
                "pas assez de salles disponibles" if groups_free
                else "les groupes sont déjà occupés sur tous les créneaux",
            ))
            continue

        (missing, _same_day, _index), slot_id, start, end, room_list = best
        results[exam['id']] = {'slot_id': slot_id, 'start': start, 'rooms': room_list}
        if missing:
            messages.append("%s : il manque %d surveillant(s)." % (exam['name'], missing))

        # 3. On réserve les ressources choisies pour les examens suivants.
        kept = {
            room_id: sup_ids for room_id, _count, sup_ids in exam['kept_rooms']
        }
        if not exam['start']:
            for group in exam['groups']:
                group_busy.setdefault(group, []).append((start, end))
        for room_id, _count, sup_ids in room_list:
            if room_id not in kept:
                rooms[room_id]['busy'].append((start, end))
            for sup_id in sup_ids:
                if sup_id not in kept.get(room_id, []):
                    reserve_supervisor(sup_id, start, end)
    return results, messages

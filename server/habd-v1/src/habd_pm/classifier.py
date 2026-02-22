'''
*****************************************************************************
* File        : classifier.py
* Module      : habd_pm
* Version     : 1.0
* Date        : 28/04/2025
* Description : Rake Identification Module
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ----------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*   1.1       17/10/2025  Kiran K    Train Formation Modified and Integrated
*****************************************************************************
'''


import csv
import os
import numpy as np
from habd_log import Log

class TrainClassifier:
    def __init__(self, sensor_distance=1.19):
        self.sensor_distance = sensor_distance  
        
        # Locomotive patterns - STRICT matching for accurate detection
        self.loco_patterns = {
            "WAG9": {"axles": 6, "ratios": [0.12, 0.12, 0.53, 0.12, 0.12], "tolerance": 0.05, "type": "GOODS"},
            "WAP7": {"axles": 6, "ratios": [0.12, 0.12, 0.53, 0.12, 0.12], "tolerance": 0.05, "type": "PASSENGER"},
            "WAG7": {"axles": 6, "ratios": [0.12, 0.12, 0.51, 0.12, 0.12], "tolerance": 0.05, "type": "GOODS"},
            "WAG5": {"axles": 6, "ratios": [0.14, 0.11, 0.49, 0.11, 0.14], "tolerance": 0.05, "type": "GOODS"},
            "WDM2": {"axles": 6, "ratios": [0.16, 0.13, 0.41, 0.13, 0.16], "tolerance": 0.05, "type": "GOODS"},
            "WDG2": {"axles": 6, "ratios": [0.13, 0.13, 0.46, 0.13, 0.13], "tolerance": 0.05, "type": "GOODS"},
            "WAP4": {"axles": 6, "ratios": [0.15, 0.12, 0.46, 0.12, 0.15], "tolerance": 0.05, "type": "PASSENGER"},
            "WAP5": {"axles": 4, "ratios": [0.22, 0.57, 0.22], "tolerance": 0.05, "type": "PASSENGER"},
            "WAG12": {"axles": 8, "ratios": [0.08, 0.23, 0.08, 0.19, 0.08, 0.23, 0.08], "tolerance": 0.10, "type": "GOODS"},
        }
        
        # Goods locos - used for validation
        self.goods_locos = {"WAG9", "WAG7", "WAG5", "WDM2", "WDG2", "WAG12"}
        
        # Passenger locos - used for validation
        self.passenger_locos = {"WAP7", "WAP4", "WAP5"}

        # Coach/Wagon patterns - SEPARATED by train type context
        self.coach_wagon_patterns = {
            # WAGON PATTERNS - Multiple types for goods trains
            # All will be consolidated to "WAGON" after detection
            "WAGON_STANDARD": {"axles": 4, "ratios": [0.24, 0.52, 0.24], "tolerance": 0.10, "category": "WAGON"},
            "WAGON_BCN": {"axles": 4, "ratios": [0.22, 0.56, 0.22], "tolerance": 0.10, "category": "WAGON"},
            "WAGON_OLD": {"axles": 4, "ratios": [0.26, 0.48, 0.26], "tolerance": 0.10, "category": "WAGON"},
            "WAGON_HOPPER": {"axles": 4, "ratios": [0.20, 0.60, 0.20], "tolerance": 0.10, "category": "WAGON"},
            
            # PASSENGER COACH PATTERNS - Distinct from wagons
            "ICF": {"axles": 4, "ratios": [0.16, 0.68, 0.16], "tolerance": 0.08, "category": "COACH"},
            "LHB": {"axles": 4, "ratios": [0.14, 0.70, 0.14], "tolerance": 0.08, "category": "COACH"},
            "EMU": {"axles": 4, "ratios": [0.13, 0.73, 0.13], "tolerance": 0.08, "category": "COACH"},
            "Vande Bharat": {"axles": 4, "ratios": [0.14, 0.68, 0.14], "tolerance": 0.08, "category": "COACH"},
            
            # BRAKE VAN PATTERNS
            "BRAKE_VAN_4": {"axles": 4, "ratios": [0.24, 0.52, 0.24], "tolerance": 0.12, "category": "WAGON"},
            "BRAKE_VAN_2": {"axles": 2, "distance": 5.4, "tolerance": 1.2, "category": "WAGON"}, 
        }

    def normalize_ratios(self, distances):
        """Convert distances to normalized ratios"""
        total = sum(distances)
        if total == 0:
            return []
        return [d / total for d in distances]

    def is_valid_4axle_pattern(self, distances):
        """
        Check if a 3-distance pattern represents a valid 4-axle unit
        without strict ratio matching - just basic sanity checks
        This is a FALLBACK for patterns that don't match any specific type
        """
        if len(distances) != 3:
            return False
        
        # Calculate basic statistics
        total = sum(distances)
        ratios = [d / total for d in distances]
        
        # Check 1: Total distance should be reasonable (8-16m typical)
        if total < 7.0 or total > 18.0:
            return False
        
        # Check 2: Middle distance should be larger (bogie spacing)
        # Middle should be at least 40% of total, but not more than 80%
        if ratios[1] < 0.35 or ratios[1] > 0.85:
            return False
        
        # Check 3: Side ratios should be somewhat balanced
        # They shouldn't differ by more than 3:1
        side_ratio = max(ratios[0], ratios[2]) / (min(ratios[0], ratios[2]) + 0.001)
        if side_ratio > 3.0:
            return False
        
        # Check 4: Each individual distance should be reasonable
        # Axle spacing: 1.2m - 4.5m, Bogie spacing: 4.0m - 12.0m
        if (distances[0] < 1.0 or distances[0] > 5.0 or
            distances[2] < 1.0 or distances[2] > 5.0 or
            distances[1] < 3.5 or distances[1] > 12.0):
            return False
        
        return True

    def pattern_match_score(self, observed_ratios, expected_ratios, tolerance):
        """Calculate match score with VERY strict criteria"""
        if len(observed_ratios) != len(expected_ratios):
            return 0.0
        
        # Check each ratio individually - ALL must be within tolerance
        for obs, exp in zip(observed_ratios, expected_ratios):
            error = abs(obs - exp)
            if error > tolerance:
                return 0.0  # Instant rejection if any ratio is off
        
        # Calculate score based on average error
        total_error = sum(abs(obs - exp) for obs, exp in zip(observed_ratios, expected_ratios))
        avg_error = total_error / len(observed_ratios)
        
        # Score decreases linearly with error
        score = 100 * (1 - avg_error / tolerance)
        return max(0, score)

    def find_locomotive_positions(self, axle_distances):
        """Find locomotives with VERY strict matching - handles consecutive locos"""
        all_matches = []
        N = len(axle_distances)
        
        # Try 6-axle locomotives (most common: WAG9, WAP7, etc.)
        for start_idx in range(N - 4):
            window_distances = axle_distances[start_idx:start_idx + 5]
            window_ratios = self.normalize_ratios(window_distances)
            
            for loco_name, loco_info in self.loco_patterns.items():
                if loco_info["axles"] == 6:
                    score = self.pattern_match_score(
                        window_ratios, 
                        loco_info["ratios"], 
                        loco_info["tolerance"]
                    )
                    
                    # HIGHER threshold - reduce false positives from wagon patterns
                    if score > 90:  # Increased from 85 to 90
                        all_matches.append({
                            'start_idx': start_idx,
                            'end_idx': start_idx + 5,
                            'type': loco_name,
                            'category': 'LOCOMOTIVE',
                            'score': score,
                            'axle_count': 6
                        })
        
        # Try 8-axle locomotives (WAG12)
        for start_idx in range(N - 6):
            window_distances = axle_distances[start_idx:start_idx + 7]
            window_ratios = self.normalize_ratios(window_distances)
            
            for loco_name, loco_info in self.loco_patterns.items():
                if loco_info["axles"] == 8:
                    score = self.pattern_match_score(
                        window_ratios, 
                        loco_info["ratios"], 
                        loco_info["tolerance"]
                    )
                    
                    if score > 90:
                        all_matches.append({
                            'start_idx': start_idx,
                            'end_idx': start_idx + 7,
                            'type': loco_name,
                            'category': 'LOCOMOTIVE',
                            'score': score,
                            'axle_count': 8
                        })
        
        # Try 4-axle locomotives (WAP5)
        for start_idx in range(N - 2):
            window_distances = axle_distances[start_idx:start_idx + 3]
            window_ratios = self.normalize_ratios(window_distances)
            
            for loco_name, loco_info in self.loco_patterns.items():
                if loco_info["axles"] == 4:
                    score = self.pattern_match_score(
                        window_ratios, 
                        loco_info["ratios"], 
                        loco_info["tolerance"]
                    )
                    
                    if score > 90:
                        all_matches.append({
                            'start_idx': start_idx,
                            'end_idx': start_idx + 3,
                            'type': loco_name,
                            'category': 'LOCOMOTIVE',
                            'score': score,
                            'axle_count': 4
                        })
        
        # Sort by position first (left to right), then by score
        all_matches.sort(key=lambda x: (x['start_idx'], -x['score']))
        
        # Remove overlaps - GREEDY left-to-right approach for consecutive locos
        # This allows back-to-back locomotives to be detected independently
        final_locos = []
        used_indices = set()
        
        for match in all_matches:
            overlap = False
            for idx in range(match['start_idx'], match['end_idx'] + 1):
                if idx in used_indices:
                    overlap = True
                    break
            
            if not overlap:
                final_locos.append(match)
                for idx in range(match['start_idx'], match['end_idx'] + 1):
                    used_indices.add(idx)
                
                Log.logger.info(f"   Loco Detected: {match['type']} at axles {match['start_idx']+1}-{match['end_idx']+1} (score: {match['score']:.1f}%)")
        
        return final_locos, used_indices

    def classify_emu_vs_vandebharat(self, window_ratios):
        """
        Dedicated classification between EMU and Vande Bharat based purely on ratio patterns.
        
        Key differences:
        - EMU: Wider middle spacing [0.13, 0.73, 0.13] - more space between bogies
        - Vande Bharat: Tighter middle spacing [0.14, 0.68, 0.14] - more compact design
        """
        vb_score = self.pattern_match_score(
            window_ratios,
            self.coach_wagon_patterns["Vande Bharat"]["ratios"],
            self.coach_wagon_patterns["Vande Bharat"]["tolerance"]
        )
        
        emu_score = self.pattern_match_score(
            window_ratios,
            self.coach_wagon_patterns["EMU"]["ratios"],
            self.coach_wagon_patterns["EMU"]["tolerance"]
        )
        
        # Return the type with higher score
        if vb_score > emu_score:
            return "Vande Bharat", vb_score
        elif emu_score > vb_score:
            return "EMU", emu_score
        else:

            # EMU typically has middle ratio > 0.70, VB has middle ratio around 0.68
            if len(window_ratios) == 3:
                middle_ratio = window_ratios[1]
                if middle_ratio > 0.70:
                    return "EMU", emu_score
                else:
                    return "Vande Bharat", vb_score
            return "EMU", emu_score

    def classify_wagons_coaches(self, axle_distances, used_indices, avg_speed):
        """Classify remaining axles as 4-axle wagons/coaches with MULTI-PATTERN detection"""
        N = len(axle_distances)
        wagons = []
        
        idx = 0
        while idx <= N - 1:
            # Skip locomotive axles
            if idx in used_indices:
                idx += 1
                continue
            
            # Try 2-axle brake van first
            if idx not in used_indices and idx < N - 1:
                distance = axle_distances[idx]
                
                bv2_info = self.coach_wagon_patterns.get("BRAKE_VAN_2")
                if bv2_info and abs(distance - bv2_info["distance"]) <= bv2_info["tolerance"]:
                    if idx + 1 not in used_indices:
                        wagons.append({
                            'start_idx': idx,
                            'end_idx': idx + 1,
                            'type': 'BRAKE_VAN_2',
                            'category': 'WAGON',
                            'score': 95.0,
                            'axle_count': 2
                        })
                        
                        used_indices.add(idx)
                        used_indices.add(idx + 1)
                        
                        Log.logger.info(f"  2-Axle Brake Van detected at axles {idx+1}-{idx+2} (distance: {distance:.2f}m)")
                        
                        idx += 2
                        continue
            
            # Check if we have 3 consecutive unused distances for 4-axle units
            if (idx <= N - 3 and 
                idx not in used_indices and 
                idx + 1 not in used_indices and 
                idx + 2 not in used_indices):
                
                window_distances = axle_distances[idx:idx + 3]
                window_ratios = self.normalize_ratios(window_distances)
                
                best_score = 0
                best_type = "WAGON"  # Default
                best_category = "WAGON"
                
                # Try ALL patterns
                for type_name, type_info in self.coach_wagon_patterns.items():
                    if type_info.get("axles") == 4:
                        score = self.pattern_match_score(
                            window_ratios,
                            type_info["ratios"],
                            type_info["tolerance"]
                        )
                        
                        if score > best_score:
                            best_score = score
                            best_type = type_name
                            best_category = type_info.get("category", "WAGON")
                
                # Consolidate wagon pattern types - all wagon variants map to "WAGON"
                if best_type in ["WAGON_STANDARD", "WAGON_BCN", "WAGON_OLD", "WAGON_HOPPER"]:
                    best_type = "WAGON"
                    best_category = "WAGON"
                
                # If classified as EMU or Vande Bharat, use dedicated classifier
                if best_type in ["EMU", "Vande Bharat"]:
                    best_type, best_score = self.classify_emu_vs_vandebharat(window_ratios)
                    best_category = "WAGON"  # Keep as WAGON category for consistency
                    Log.logger.info(f"  EMU/VB Classification at axles {idx+1}-{idx+4}: {best_type} (score: {best_score:.1f})")
                
                # Rename BRAKE_VAN_4 to BRAKE_VAN for consistency
                if best_type == "BRAKE_VAN_4":
                    best_type = "BRAKE_VAN"
                
                # RELAXED threshold - accept lower scores
                if best_score > 20:  # Lowered from 30 to 20
                    wagons.append({
                        'start_idx': idx,
                        'end_idx': idx + 3,
                        'type': best_type,
                        'category': best_category,
                        'score': best_score,
                        'axle_count': 4
                    })
                    
                    # Mark as used
                    for i in range(idx, idx + 4):
                        used_indices.add(i)
                    
                    idx += 4
                    continue
                
                # FALLBACK: If score too low but pattern looks like valid 4-axle unit
                # Use geometric validation instead of strict ratio matching
                elif self.is_valid_4axle_pattern(window_distances):
                    Log.logger.info(f"  Fallback detection at axles {idx+1}-{idx+4}: WAGON (geometric validation)")
                    Log.logger.info(f"     Distances: [{', '.join(f'{d:.2f}m' for d in window_distances)}], Ratios: [{', '.join(f'{r:.3f}' for r in window_ratios)}]")
                    
                    wagons.append({
                        'start_idx': idx,
                        'end_idx': idx + 3,
                        'type': 'WAGON',  # Default to wagon for fallback
                        'category': 'WAGON',
                        'score': 15.0,  # Low score to indicate fallback detection
                        'axle_count': 4
                    })
                    
                    # Mark as used
                    for i in range(idx, idx + 4):
                        used_indices.add(i)
                    
                    idx += 4
                    continue
            
            idx += 1
        
        return wagons, used_indices
    

    def apply_train_consistency_rules(self, locomotives, wagons):
            """
            Apply train consistency rules based on consist analysis:
            
            PRIORITY ORDER (checked in this sequence):
            
            Rule 0: NO LOCOMOTIVES --> EMU/Vande Bharat (HIGHEST PRIORITY - checked FIRST!)
            - If no locomotives detected --> must be self-propelled
            - Convert all ICF/LHB coaches to EMU
            - Train category: "EMU/VB"
            
            Rule 1: Brake Van --> Goods Train (ABSOLUTE INDICATOR)
            - If ANY brake van detected --> entire train is goods train
            - Convert ALL non-brake-van rakes to WAGON
            - Validate/remove passenger locomotives
            - Train category: "GOODS"
            
            Rule 2: ONLY Wagons Present --> Goods Train
            - If ONLY wagons detected (no coaches at all) --> goods train
            - Validate/remove passenger locomotives
            - Train category: "GOODS"
            
            Rule 3: Goods Loco + Only Coaches (No Wagons) --> ECS/Special Passenger Service
            - Rare case: goods loco hauling passenger coaches (Empty Coaching Stock)
            - Keep coaches as-is (LHB/ICF), don't convert to wagons
            - Apply majority coach type conversion
            - Train category: "PASSENGER" with goods loco (ECS service)
            
            Rule 4: Mixed Wagons + Coaches --> Determine by Majority
            - Count wagons vs coaches
            - If wagons dominate (>60%) --> Goods train, convert coaches to wagons
            - If coaches dominate (>60%) --> Passenger train, keep coaches
            - Train category: Based on majority
            
            Rule 5: Passenger Loco + Any Consist --> Passenger Train
            - If passenger loco detected --> passenger train
            - Apply majority coach type conversion
            - Train category: "PASSENGER"
            """
            
            # Count different types
            brake_van_count = sum(1 for w in wagons if 'BRAKE_VAN' in w['type'])
            wagon_count = sum(1 for w in wagons if w['type'] == 'WAGON')
            icf_count = sum(1 for w in wagons if w['type'] == 'ICF')
            lhb_count = sum(1 for w in wagons if w['type'] == 'LHB')
            emu_count = sum(1 for w in wagons if w['type'] == 'EMU')
            vb_count = sum(1 for w in wagons if w['type'] == 'Vande Bharat')
            
            coach_count = icf_count + lhb_count + emu_count + vb_count
            
            # Identify locomotive types
            has_goods_loco = any(loco['type'] in self.goods_locos for loco in locomotives)
            has_passenger_loco = any(loco['type'] in self.passenger_locos for loco in locomotives)
            
            Log.logger.info(f"{'='*80}")
            Log.logger.info("TRAIN CONSISTENCY ANALYSIS")
            Log.logger.info(f"{'='*80}")
            Log.logger.info(f"  Locomotives: {len(locomotives)}")
            if locomotives:
                loco_types = [loco['type'] for loco in locomotives]
                Log.logger.info(f"    Types: {', '.join(loco_types)}")
                Log.logger.info(f"    Goods Locos: {has_goods_loco}, Passenger Locos: {has_passenger_loco}")
            Log.logger.info(f"  Brake Vans: {brake_van_count}")
            Log.logger.info(f"  Wagons: {wagon_count}")
            Log.logger.info(f"  ICF Coaches: {icf_count}")
            Log.logger.info(f"  LHB Coaches: {lhb_count}")
            Log.logger.info(f"  EMU Coaches: {emu_count}")
            Log.logger.info(f"  Vande Bharat Coaches: {vb_count}")
            Log.logger.info(f"  Total Coaches: {coach_count}")
            
            # RULE 0: NO LOCOMOTIVES --> EMU/VANDE BHARAT (HIGHEST PRIORITY - Check first!)
            if len(locomotives) == 0:
                # If EMU or Vande Bharat already detected
                if emu_count > 0 or vb_count > 0:
                    Log.logger.info(f"   CONDITION 0: EMU/Vande Bharat Train (No locomotives, EMU/VB detected)")
                    return locomotives, wagons, "EMU/VB"
                
                # If only ICF or LHB coaches present (no wagons, no brake van)
                if (icf_count > 0 or lhb_count > 0) and wagon_count == 0 and brake_van_count == 0:
                    Log.logger.warning(f"     CONDITION 0: EMU/Vande Bharat Train (No locomotives, only coaches)")
                    Log.logger.debug(f"     Trains without locomotives are self-propelled EMU/Vande Bharat")
                    Log.logger.debug(f"     Converting all coaches to EMU for further VB detection")
                    
                    # Convert ICF/LHB to EMU (default for self-propelled coaches)
                    for wagon in wagons:
                        if wagon['type'] in ['ICF', 'LHB']:
                            old_type = wagon['type']
                            wagon['type'] = 'EMU'
                            Log.logger.info(f"       {old_type} --> EMU (axles {wagon['start_idx']+1}-{wagon['end_idx']+1})")
                    
                    return locomotives, wagons, "EMU/VB"
            
            # RULE 1: BRAKE VAN --> GOODS TRAIN (ABSOLUTE INDICATOR - highest priority)
            if brake_van_count > 0:
                Log.logger.warning(f"     CONDITION 1: Brake Van Detected --> Goods Train (ABSOLUTE)")
                Log.logger.debug(f"     Brake van is the definitive indicator of a goods train")
                Log.logger.debug(f"     Converting all non-brake-van rakes to WAGON")
                
                # Convert all non-brake-van wagons to WAGON
                for wagon in wagons:
                    if 'BRAKE_VAN' not in wagon['type']:
                        old_type = wagon['type']
                        wagon['type'] = 'WAGON'
                        if old_type != 'WAGON':
                            Log.logger.info(f"       {old_type} --> WAGON (axles {wagon['start_idx']+1}-{wagon['end_idx']+1})")
                
                # Validate and filter locomotives
                valid_locos = []
                for loco in locomotives:
                    if loco['type'] in self.passenger_locos:
                        Log.logger.warning(f"        REJECTING passenger loco {loco['type']} at axles {loco['start_idx']+1}-{loco['end_idx']+1}")
                        Log.logger.warning(f"        Reason: Brake van present - must be goods train with goods locos only")
                    else:
                        valid_locos.append(loco)
                
                if len(valid_locos) < len(locomotives):
                    Log.logger.warning(f"     --> Removed {len(locomotives) - len(valid_locos)} passenger locomotive(s)")
                
                return valid_locos, wagons, "GOODS"
            
            # RULE 2: ONLY WAGONS (No Coaches) --> GOODS TRAIN
            if wagon_count > 0 and coach_count == 0:
                Log.logger.warning(f"     CONDITION 2: Only Wagons Detected --> Goods Train")
                Log.logger.debug(f"     No coaches present, only freight wagons")
                
                # Validate and filter locomotives
                valid_locos = []
                for loco in locomotives:
                    if loco['type'] in self.passenger_locos:
                        Log.logger.info(f"        REJECTING passenger loco {loco['type']} at axles {loco['start_idx']+1}-{loco['end_idx']+1}")
                        Log.logger.warning(f"        Reason: Only wagons present - must be goods train")
                    else:
                        valid_locos.append(loco)
                
                if len(valid_locos) < len(locomotives):
                    Log.logger.warning(f"     --> Removed {len(locomotives) - len(valid_locos)} passenger locomotive(s)")
                
                return valid_locos, wagons, "GOODS"
            
            # RULE 3: GOODS LOCO + ONLY COACHES (No Wagons, No Brake Van) --> ECS/Special Service
            if (has_goods_loco and not has_passenger_loco and 
                coach_count > 0 and wagon_count == 0 and brake_van_count == 0):
                
                Log.logger.warning(f"     CONDITION 3: Goods Loco + Only Coaches --> ECS/Special Passenger Service")
                Log.logger.debug(f"     Rare case: Goods locomotive hauling passenger coaches")
                Log.logger.debug(f"     Likely Empty Coaching Stock (ECS) or special service")
                Log.logger.debug(f"     Keeping coaches as-is (not converting to wagons)")
                
                # Apply majority coach type (ICF vs LHB)
                if icf_count > 0 or lhb_count > 0:
                    majority_type = 'LHB' if lhb_count > icf_count else 'ICF'
                    minority_type = 'ICF' if majority_type == 'LHB' else 'LHB'
                    
                    if icf_count > 0 and lhb_count > 0:  # Only if both types present
                        Log.logger.info(f"     Majority coach type: {majority_type} ({lhb_count if majority_type == 'LHB' else icf_count} coaches)")
                        Log.logger.warning(f"     Converting {minority_type} coaches to {majority_type}")
                        
                        # Convert minority to majority
                        for wagon in wagons:
                            if wagon['type'] == minority_type:
                                wagon['type'] = majority_type
                                Log.logger.warning(f"       {minority_type} --> {majority_type} (axles {wagon['start_idx']+1}-{wagon['end_idx']+1})")
                
                return locomotives, wagons, "PASSENGER"
            
            # RULE 4: MIXED WAGONS + COACHES --> Determine by Majority (60% threshold)
            if wagon_count > 0 and coach_count > 0:
                total_rolling_stock = wagon_count + coach_count
                wagon_percentage = (wagon_count / total_rolling_stock) * 100
                coach_percentage = (coach_count / total_rolling_stock) * 100
                
                Log.logger.warning(f"    Mixed Consist Detected:")
                Log.logger.debug(f"    Wagons: {wagon_count} ({wagon_percentage:.1f}%)")
                Log.logger.debug(f"    Coaches: {coach_count} ({coach_percentage:.1f}%)")
                
                # Wagons dominate (>60%) --> Goods train
                if wagon_percentage > 60:
                    Log.logger.warning(f"     CONDITION 4a: Wagons Dominate ({wagon_percentage:.1f}%) --> Goods Train")
                    Log.logger.debug(f"     Converting coaches to wagons")
                    
                    # Convert all coaches to wagons
                    for wagon in wagons:
                        if wagon['type'] in ['ICF', 'LHB']:
                            old_type = wagon['type']
                            wagon['type'] = 'WAGON'
                            Log.logger.warning(f"       {old_type} --> WAGON (axles {wagon['start_idx']+1}-{wagon['end_idx']+1})")
                    
                    # Validate locomotives
                    valid_locos = []
                    for loco in locomotives:
                        if loco['type'] in self.passenger_locos:
                            Log.logger.warning(f"       Warning: Passenger loco {loco['type']} with majority wagons")
                            Log.logger.debug(f"       Keeping it but flagging inconsistency")
                        valid_locos.append(loco)
                    
                    return valid_locos, wagons, "GOODS"
                
                # Coaches dominate (>60%) --> Passenger train
                elif coach_percentage > 60:
                    Log.logger.warning(f"     CONDITION 4b: Coaches Dominate ({coach_percentage:.1f}%) --> Passenger Train")
                    Log.logger.debug(f"     Keeping coaches, treating wagons as part of mixed consist")
                    
                    # Apply majority coach type
                    if icf_count > 0 or lhb_count > 0:
                        majority_type = 'LHB' if lhb_count > icf_count else 'ICF'
                        minority_type = 'ICF' if majority_type == 'LHB' else 'LHB'
                        
                        if icf_count > 0 and lhb_count > 0:
                            Log.logger.info(f"     Majority coach type: {majority_type}")
                            
                            for wagon in wagons:
                                if wagon['type'] == minority_type:
                                    wagon['type'] = majority_type
                                    Log.logger.warning(f"       {minority_type} --> {majority_type} (axles {wagon['start_idx']+1}-{wagon['end_idx']+1})")
                    
                    return locomotives, wagons, "PASSENGER"
                
                # Neither dominates (40-60% range) --> Keep as detected
                else:
                    Log.logger.warning(f"     CONDITION 4c: Balanced Mix --> Keep as Detected")
                    Log.logger.debug(f"     No clear majority, keeping original classification")
                    
                    # Use locomotive type to decide
                    if has_passenger_loco:
                        return locomotives, wagons, "PASSENGER"
                    elif has_goods_loco:
                        return locomotives, wagons, "GOODS"
                    else:
                        return locomotives, wagons, "MIXED"
            
            # RULE 5: PASSENGER LOCO + ANY CONSIST --> Passenger Train
            if has_passenger_loco and len(locomotives) > 0:
                Log.logger.warning(f"     CONDITION 5: Passenger Locomotive Detected --> Passenger Train")
                
                # Apply majority coach type
                if icf_count > 0 or lhb_count > 0:
                    majority_type = 'LHB' if lhb_count > icf_count else 'ICF'
                    minority_type = 'ICF' if majority_type == 'LHB' else 'LHB'
                    
                    if icf_count > 0 and lhb_count > 0:
                        Log.logger.info(f"     Majority coach type: {majority_type}")
                        
                        for wagon in wagons:
                            if wagon['type'] == minority_type:
                                wagon['type'] = majority_type
                                Log.logger.warning(f"       {minority_type} --> {majority_type} (axles {wagon['start_idx']+1}-{wagon['end_idx']+1})")
                
                return locomotives, wagons, "PASSENGER"
            
            # DEFAULT: Mixed or unclear composition
            Log.logger.critical(f"    --> No specific rule applied (mixed or unclear composition)")
            if coach_count > wagon_count:
                return locomotives, wagons, "PASSENGER"
            elif wagon_count > 0:
                return locomotives, wagons, "GOODS"
            else:
                return locomotives, wagons, "UNKNOWN"


    def detect_trailing_2axle_brakevan(self, wagons, axle_distances, all_used_indices):
        """
        Specifically detect 2-axle brake van at the end of the train
        This runs AFTER main classification to catch brake vans that might have been
        absorbed into the last coach/wagon pattern
        """
        N = len(axle_distances)
        
        # Check if last 2 axles could be a brake van
        if N < 2:
            return wagons, all_used_indices
        
        # Get the last distance
        last_distance = axle_distances[-1]
        
        # Check if it matches 2-axle brake van pattern (4.2m - 6.6m range)
        bv2_info = self.coach_wagon_patterns.get("BRAKE_VAN_2")
        if bv2_info:
            expected = bv2_info["distance"]
            tolerance = bv2_info["tolerance"]
            
            if abs(last_distance - expected) <= tolerance:
                # This looks like a 2-axle brake van!
                # Check if the last wagon is a 4-axle unit that might have consumed it
                if wagons and wagons[-1]['axle_count'] == 4:
                    last_wagon = wagons[-1]
                    
                    # Check if the last wagon's end index covers the final 2 axles
                    if last_wagon['end_idx'] >= N - 2:
                        Log.logger.warning(f"     Detected 2-axle brake van at end (distance: {last_distance:.2f}m)")
                        Log.logger.warning(f"     Re-classifying last 2 axles from {last_wagon['type']} to BRAKE_VAN_2")
                        
                        # Remove the last wagon
                        wagons.pop()
                        
                        # Re-add it as a 2-axle coach (if it was 4-axle, it becomes 2-axle)
                        if last_wagon['end_idx'] - last_wagon['start_idx'] == 3:
                            # It was 4 distances (4 axles), now split it
                            wagons.append({
                                'start_idx': last_wagon['start_idx'],
                                'end_idx': last_wagon['start_idx'] + 2,  # First 2 axles only
                                'type': last_wagon['type'],
                                'category': 'WAGON',
                                'score': last_wagon['score'],
                                'axle_count': 4  # Still 4 axles, just first portion
                            })
                        
                        # Add the 2-axle brake van
                        wagons.append({
                            'start_idx': N - 2,
                            'end_idx': N - 1,
                            'type': 'BRAKE_VAN_2',
                            'category': 'WAGON',
                            'score': 95.0,
                            'axle_count': 2
                        })
                        
                        # Update used indices
                        all_used_indices.add(N - 2)
                        all_used_indices.add(N - 1)
                        
                        return wagons, all_used_indices
        
        return wagons, all_used_indices

    def detect_vande_bharat_train(self, wagons, no_of_locos, total_axles):
        """
        Determine if the entire train is Vande Bharat based on consist analysis.
        This runs after individual coach classification.
        """
        if no_of_locos > 0:
            return False  # Vande Bharat doesn't have separate locos
        
        if not wagons:
            return False
        
        # Count coach types
        vb_coaches = sum(1 for w in wagons if w['type'] == 'Vande Bharat')
        emu_coaches = sum(1 for w in wagons if w['type'] == 'EMU')
        total_coaches = len(wagons)
        
        # Vande Bharat indicators:
        # 1. Typical consist: 8 or 16 coaches (32 or 64 axles)
        # 2. All 4-axle coaches
        # 3. No locomotives
        # 4. Majority of coaches already classified as Vande Bharat
        
        is_typical_vb_length = total_axles in [32, 64]
        all_four_axle = all(w['axle_count'] == 4 for w in wagons)
        
        # Decision logic based on consist pattern
        if vb_coaches > emu_coaches and vb_coaches / total_coaches > 0.5:
            # Majority are VB coaches
            return True
        elif is_typical_vb_length and all_four_axle and total_coaches in [8, 16]:
            # Perfect VB consist pattern
            return True
        elif vb_coaches > 0 and emu_coaches == 0 and all_four_axle:
            # Only VB coaches detected, no EMU
            return True
        
        return False

    def classify_train(self, p1_data, p2_data):
        """Main classification method"""
        Log.logger.info("="*80)
        Log.logger.info("TRAIN CLASSIFIER - HIGH ACCURACY PATTERN MATCHING")
        Log.logger.info("="*80)
        
        # Check if p1_data is from WheelTimestampExtractor (dictionary format)
        if isinstance(p1_data, dict):
            wheel_arr_ts_p1 = p1_data.get('wheel_arr_ts_p1', [])
            avg_speed = p1_data.get('avg_speed', 50.0)
        else:
            wheel_arr_ts_p1 = [float(row[0]) for row in p1_data[1:] if len(row) >= 2 and row[1].strip() == "1"]
            speeds, avg_speed = self.calculate_speed(p1_data, p2_data)
        
        N = len(wheel_arr_ts_p1)
        
        Log.logger.info(f"Total Axles Detected: {N}")
        Log.logger.info(f"Average Speed: {avg_speed:.1f} km/h")
        
        if N < 4:
            Log.logger.critical("Insufficient axles detected for classification.")
            return None
        
        # Calculate axle distances from timestamps
        axle_distances = []
        speed_mps = avg_speed / 3.6
        
        for i in range(1, N):
            time_diff = wheel_arr_ts_p1[i] - wheel_arr_ts_p1[i-1]
            distance = time_diff * speed_mps
            axle_distances.append(distance)
        
        #Log.logger.debug(f"  Axle distances : {[f'{d:.2f}m' for d in axle_distances[:20]]}")
        Log.logger.debug(f"Axle distances : {[f'{d:.2f}m' for d in axle_distances[:]]}") #Added by KIRAN
        #print(f"Axle distances (last 10): {[f'{d:.2f}m' for d in axle_distances[-10:]]}")
        
        # Step 1: Find locomotives with STRICT matching
        locomotives, loco_used_indices = self.find_locomotive_positions(axle_distances)
        
        # IMPROVED Department Vehicle Detection
        # Check AFTER locomotive detection to avoid misclassifying solo locos
        # If odd axle count AND no locomotive detected, it's likely a department vehicle
        if N in [1, 2, 3, 5, 7, 8, 9] and len(locomotives) == 0:
            Log.logger.info(f"Department Vehicle detected ({N} axles - odd count, no locomotive pattern)")
            rake_ids = ["U1"]
            axle_ids = [f"U1-{j+1}" for j in range(N)]
            
            Log.logger.warning(
                f'TRAINTYPESTATS|{N}|Department_Vehicle|UnknownLoco|'
                f'LOCO=0|ICF=0|LHB=0|UNDEF=1|BRVAN=0|WAGON=0|VANDEBHARAT=0'
            )
            
            return {
                "train_type": "Department_Vehicle",
                "no_of_rakes": 1,
                "no_of_locos": 0,
                "no_of_coach_wagon": 0,
                "no_of_brake_vans": 0,
                "rake_ids": rake_ids,
                "axle_ids": axle_ids,
            }
        
        # Special case: 4-axle vehicle that doesn't match any known pattern
        # Will be detected AFTER main classification fails
        is_potential_dept_vehicle_4axle = (N == 4)
        
        Log.logger.info(f"{'='*80}")
        Log.logger.info(f"LOCOMOTIVES DETECTED: {len(locomotives)}")
        Log.logger.info(f"{'='*80}")
        for loco in locomotives:
            distances_str = ", ".join([f"{axle_distances[i]:.2f}m" for i in range(loco['start_idx'], loco['end_idx'])])
            Log.logger.info(f"  Axles {loco['start_idx']+1}-{loco['end_idx']+1}: {loco['type']}")
            Log.logger.info(f"    Score: {loco['score']:.1f}%, Distances: [{distances_str}]")
        
        # Step 2: Classify remaining as wagons with multi-pattern detection
        wagons, all_used_indices = self.classify_wagons_coaches(axle_distances, loco_used_indices, avg_speed)
        
        # Step 2.5: Check for 2-axle brake van at the end (might have been absorbed)
        wagons, all_used_indices = self.detect_trailing_2axle_brakevan(wagons, axle_distances, all_used_indices)
        
        # Step 2.75: Apply train consistency rules BEFORE VB detection
        locomotives, wagons, train_category = self.apply_train_consistency_rules(locomotives, wagons)
        
        # Step 3: Check if this is a Vande Bharat train based on consist (only if not goods/passenger)
        is_vande_bharat = False
        if train_category == "EMU/VB":
            is_vande_bharat = self.detect_vande_bharat_train(wagons, len(locomotives), N)
        
        if is_vande_bharat:
            Log.logger.info(f"  {'='*80}")
            Log.logger.info("VANDE BHARAT TRAIN DETECTED!")
            Log.logger.info(f"{'='*80}")
            Log.logger.info(f"  Indicators:")
            Log.logger.info(f"    - No locomotives: ")
            Log.logger.info(f"    - Total axles: {N} (typical VB: 32 or 64)")
            Log.logger.info(f"    - Coach count: {len(wagons)} (typical VB: 8 or 16)")
            Log.logger.info(f"    - Consist pattern matches Vande Bharat")
            
            # Reclassify all coaches as Vande Bharat if consist indicates VB
            for wagon in wagons:
                if wagon['type'] in ['EMU', 'ICF', 'LHB']:
                    wagon['type'] = 'Vande Bharat'
        
        # Step 4: Identify brake van (last 4-axle wagon) - but not for VB/EMU or if already classified
        # Only do this if no brake van detected yet and it's not EMU/VB
        has_brake_van_already = any('BRAKE_VAN' in w['type'] for w in wagons)
        
        if (not is_vande_bharat and 
            not any(w['type'] in ['EMU', 'Vande Bharat'] for w in wagons) and
            not has_brake_van_already):
            if wagons and wagons[-1]['type'] == 'WAGON' and wagons[-1]['axle_count'] == 4:
                # Check if this is likely a goods train (would have brake van)
                wagon_count = sum(1 for w in wagons if w['type'] == 'WAGON')
                if wagon_count > len(wagons) * 0.5:  # Majority are wagons
                    wagons[-1]['type'] = 'BRAKE_VAN'
                    Log.logger.info(f"Last wagon (axles {wagons[-1]['start_idx']+1}-{wagons[-1]['end_idx']+1}) identified as BRAKE_VAN")
        
        Log.logger.info(f"{'='*80}")
        Log.logger.info(f"WAGONS/COACHES DETECTED: {len(wagons)}")
        Log.logger.info(f"{'='*80}")
        #for i, wagon in enumerate(wagons[:10]):
        for i, wagon in enumerate(wagons[:]): # Added by KIRAN
            distances_str = ", ".join([f"{axle_distances[j]:.2f}m" for j in range(wagon['start_idx'], wagon['end_idx'])])
            Log.logger.info(f"  Axles {wagon['start_idx']+1}-{wagon['end_idx']+1}: {wagon['type']}")
            Log.logger.info(f"    Score: {wagon['score']:.1f}%, Distances: [{distances_str}]")

        #COMMENTED BY KIRAN
        # if len(wagons) > 10:
        #     Log.logger.info(f"  ... and {len(wagons) - 10} more wagons")
        #     # Show last one
        #     last = wagons[-1]
        #     distances_str = ", ".join([f"{axle_distances[j]:.2f}m" for j in range(last['start_idx'], last['end_idx'])])
        #     Log.logger.info(f"  Axles {last['start_idx']+1}-{last['end_idx']+1}: {last['type']} (LAST)")
        #     Log.logger.info(f"    Score: {last['score']:.1f}%, Distances: [{distances_str}]")
        
        # Count classified axles
        classified_axles = sum(unit['axle_count'] for unit in locomotives + wagons)
        unclassified_count = N - classified_axles
        
        # Special handling for 4-axle department vehicle
        # If it's a 4-axle train with NO locomotives and NO proper wagons/coaches detected
        if is_potential_dept_vehicle_4axle and len(locomotives) == 0 and len(wagons) == 0:
            Log.logger.info(f"   4-axle vehicle detected with no recognizable pattern")
            Log.logger.warning(f"   Classifying as Department Vehicle")
            
            Log.logger.warning(
                f'TRAINTYPESTATS|{N}|Department_Vehicle|UnknownLoco|'
                f'LOCO=0|ICF=0|LHB=0|UNDEF=1|BRVAN=0|WAGON=0|VANDEBHARAT=0'
            )
            
            return {
                "train_type": "Department_Vehicle",
                "no_of_rakes": 1,
                "no_of_locos": 0,
                "no_of_coach_wagon": 0,
                "no_of_brake_vans": 0,
                "rake_ids": ["U1"],
                "axle_ids": [f"U1-{j+1}" for j in range(N)],
                "average_speed": avg_speed
            }
        
        # If classification rate is very poor (< 50%) for small trains, treat as department vehicle
        if N <= 12 and classified_axles < N * 0.5:
            Log.logger.info(f"   Small train ({N} axles) with poor classification rate ({classified_axles}/{N})")
            Log.logger.warning(f"   Likely a department or maintenance vehicle")
            
            Log.logger.warning(
                f'TRAINTYPESTATS|{N}|Department_Vehicle|UnknownLoco|'
                f'LOCO=0|ICF=0|LHB=0|UNDEF=1|BRVAN=0|WAGON=0|VANDEBHARAT=0'
            )
            
            return {
                "train_type": "Department_Vehicle",
                "no_of_rakes": 1,
                "no_of_locos": 0,
                "no_of_coach_wagon": 0,
                "no_of_brake_vans": 0,
                "rake_ids": ["U1"],
                "axle_ids": [f"U1-{j+1}" for j in range(N)],
                "average_speed": avg_speed
            }
        
        Log.logger.info(f"{'='*80}")
        Log.logger.info("CLASSIFICATION STATISTICS")
        Log.logger.info(f"{'='*80}")
        Log.logger.info(f"  Total Axles: {N}")
        Log.logger.info(f"  Classified: {classified_axles} ({classified_axles/N*100:.1f}%)")
        Log.logger.info(f"  Unclassified: {unclassified_count} ({unclassified_count/N*100:.1f}%)")
        
        # Build result
        no_of_locos = len(locomotives)
        no_of_wagons = 0
        no_of_coaches = 0
        no_of_brake_vans = 0
        
        rake_ids = []
        axle_ids = []
        loco_types = []
        
        # Combine and sort all units by position
        all_units = locomotives + wagons
        all_units.sort(key=lambda x: x['start_idx'])
        
        # Build rake_ids and axle_ids
        loco_counter = 0
        wagon_counter = 0
        coach_counter = 0
        brake_van_counter = 0
        
        for unit in all_units:
            if unit['category'] == 'LOCOMOTIVE':
                loco_counter += 1
                rake_ids.append(f"L{loco_counter}")
                loco_types.append(unit['type'])
                for j in range(unit['axle_count']):
                    axle_ids.append(f"L{loco_counter}-{j+1}")
            else:
                if 'BRAKE_VAN' in unit['type']:  # Handles both BRAKE_VAN and BRAKE_VAN_2
                    brake_van_counter += 1
                    no_of_brake_vans += 1
                    rake_ids.append(f"BV{brake_van_counter}")
                    for j in range(unit['axle_count']):
                        axle_ids.append(f"BV{brake_van_counter}-{j+1}")
                elif unit['type'] == 'WAGON':
                    wagon_counter += 1
                    no_of_wagons += 1
                    rake_ids.append(f"W{wagon_counter}")
                    for j in range(unit['axle_count']):
                        axle_ids.append(f"W{wagon_counter}-{j+1}")
                else:
                    coach_counter += 1
                    no_of_coaches += 1
                    rake_ids.append(f"C{coach_counter}")
                    for j in range(unit['axle_count']):
                        axle_ids.append(f"C{coach_counter}-{j+1}")
        
        # Determine train type with improved logic based on consistency rules
        loco_type = loco_types[0] if loco_types else "UnknownLoco"
        
        # Check if brake van present
        has_brake_van = any('BRAKE_VAN' in w['type'] for w in wagons)
        
        # Check if it's a goods loco
        is_goods_loco = loco_type in self.goods_locos if loco_types else False
        is_passenger_loco = loco_type in self.passenger_locos if loco_types else False
        
        # SPECIAL CASE: Solo locomotive (light engine movement)
        if no_of_locos > 0 and no_of_wagons == 0 and no_of_coaches == 0 and no_of_brake_vans == 0:
            if no_of_locos == 1:
                train_type = f"Light Locomotive ({loco_type})"
            else:
                train_type = f"Light Locomotives ({no_of_locos}× {loco_type})"
        elif no_of_locos == 0:
            if is_vande_bharat or any(w['type'] == 'Vande Bharat' for w in wagons):
                train_type = "Vande Bharat"
            elif any(w['type'] == 'EMU' for w in wagons):
                train_type = "EMU"
            else:
                train_type = "Unknown Train"
        else:
            # Locomotive present - determine based on composition
            if has_brake_van:
                # Brake van present --> Goods train (regardless of loco type)
                train_type = f"Goods Train ({loco_type})"
            elif no_of_wagons > no_of_coaches:
                # More wagons than coaches --> Goods train
                train_type = f"Goods Train ({loco_type})"
            elif no_of_coaches > 0 and no_of_wagons == 0:
                # Only coaches present
                if is_goods_loco:
                    # Special case: Goods loco with only coaches = ECS
                    # Determine coach type based on majority
                    icf_count = sum(1 for w in wagons if w['type'] == 'ICF')
                    lhb_count = sum(1 for w in wagons if w['type'] == 'LHB')
                    
                    if lhb_count > icf_count:
                        coach_type = "LHB"
                    elif icf_count > 0:
                        coach_type = "ICF"
                    else:
                        coach_type = "Coach"
                    
                    train_type = f"{coach_type} Train ({loco_type}) - ECS/Special"
                else:
                    # Regular passenger train
                    # Determine coach type based on majority
                    icf_count = sum(1 for w in wagons if w['type'] == 'ICF')
                    lhb_count = sum(1 for w in wagons if w['type'] == 'LHB')
                    
                    if lhb_count > icf_count:
                        coach_type = "LHB"
                    elif icf_count > 0:
                        coach_type = "ICF"
                    else:
                        coach_type = "Coach"
                    
                    train_type = f"{coach_type} Train ({loco_type})"
            elif no_of_coaches > 0 and no_of_wagons > 0:
                # Mixed consist - use category from consistency rules
                if train_category == "PASSENGER":
                    icf_count = sum(1 for w in wagons if w['type'] == 'ICF')
                    lhb_count = sum(1 for w in wagons if w['type'] == 'LHB')
                    
                    if lhb_count > icf_count:
                        coach_type = "LHB"
                    elif icf_count > 0:
                        coach_type = "ICF"
                    else:
                        coach_type = "Coach"
                    
                    train_type = f"{coach_type} Train ({loco_type}) - Mixed Consist"
                else:
                    train_type = f"Goods Train ({loco_type}) - Mixed Consist"
            else:
                train_type = f"Train ({loco_type})"
        
        # Handle unclassified axles
        if unclassified_count > 0:
            Log.logger.critical(f"    Warning: {unclassified_count} axles remain unclassified")
            rake_ids.append("U1")
            for j in range(unclassified_count):
                axle_ids.append(f"U1-{j+1}")
        
        total_rakes = len(locomotives) + len(wagons) + (1 if unclassified_count > 0 else 0)
        
        result = {
            "train_type": train_type,
            "no_of_rakes": total_rakes,
            "no_of_locos": no_of_locos,
            "no_of_coach_wagon": no_of_wagons + no_of_coaches,
            "no_of_brake_vans": no_of_brake_vans,
            "rake_ids": rake_ids,
            "axle_ids": axle_ids,
            "average_speed": avg_speed
        }
        
        # Logging
        vb_count = sum(1 for w in wagons if w["type"] == "Vande Bharat")
        Log.logger.info(
            f'TRAINTYPESTATS|{N}|{train_type}|{loco_type}|'
            f'LOCO={no_of_locos}|ICF={sum(1 for w in wagons if w["type"] == "ICF")}|'
            f'LHB={sum(1 for w in wagons if w["type"] == "LHB")}|'
            f'UNDEF={1 if unclassified_count > 0 else 0}|BRVAN={no_of_brake_vans}|'
            f'WAGON={no_of_wagons}|VANDEBHARAT={vb_count}|EMU={sum(1 for w in wagons if w["type"] == "EMU")}'
        )
        
        Log.logger.info(f"{'='*80}")
        Log.logger.info("FINAL CLASSIFICATION SUMMARY")
        Log.logger.info(f"{'='*80}")
        Log.logger.info(f"  Train Type: {train_type}")
        Log.logger.info(f"  Locomotives: {no_of_locos} ({', '.join(set(loco_types)) if loco_types else 'None'})")
        Log.logger.info(f"  Wagons: {no_of_wagons}")
        Log.logger.info(f"  Coaches: {no_of_coaches}")
        Log.logger.info(f"  Brake Vans: {no_of_brake_vans}")
        Log.logger.info(f"  Unclassified: {unclassified_count} axles" if unclassified_count > 0 else "  Unclassified: 0")
        Log.logger.info(f"  Total Rakes: {total_rakes}")
        Log.logger.info(f"  Average Speed: {avg_speed:.1f} km/h")
        Log.logger.info(f"{'='*80}")
        
        return result
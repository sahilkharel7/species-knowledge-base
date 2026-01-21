library(terra)
library(sdm)
library(dplyr)
library(usdm)
library(sf)
library(readxl)

# Session Info for Ben
# ------------------------
# sessionInfo()
# sink("/Volumes/Mainali22TBSDM/Occurrences_processed_5K_reproj/R_session_info.txt")
# sessionInfo()
# sink()


rm(list = ls())



# get the base path to the directory that holds all folders
root_path <- "/Volumes/Mainali22TBSDM"; print(root_path)


# bring contiguous US shapefile derived from PRISM raster of elevation
usshp <- vect(file.path(root_path, "DATA_SDM_covariates/US_shpfile_from_PRISM_us_dem_800m_bil/PRISM_us_dem_800m_bil_R.shp"))
# plot(usshp)


# ---------- biome 1000m --------------

biom_1stSet_1000m <- rast(file.path(root_path, "DATA_SDM_covariates/SDM_covariates_1km_final_SingleFile/SDM_covariates_1km_final_multi_band_spatraster.tif"))
biom_1stSet_1000m
names(biom_1stSet_1000m)

nlcd2001_1000m <- rast(file.path(root_path, "DATA_SDM_covariates/SDM_covariates_1km_final_SingleFile/nlcd2001_pct1000m_composite_16bit_int.tif"))
nlcd2001_1000m
# plot(nlcd2001_1000m)
nlcd2001_1000m <- nlcd2001_1000m[[-2]]
# plot(nlcd2001_1000m)


nlcd2021_1000m <- rast(file.path(root_path, "DATA_SDM_covariates/SDM_covariates_1km_final_SingleFile/nlcd2021_pct1000m_composite_16bit_int.tif"))
nlcd2021_1000m
# plot(nlcd2021_1000m)
nlcd2021_1000m <- nlcd2021_1000m[[-2]]
# plot(nlcd2021_1000m)

names(nlcd2001_1000m) == names(nlcd2021_1000m)


biom_1000m <- c(biom_1stSet_1000m, nlcd2001_1000m)
biom_1000m

biom_pred_1000m <- c(biom_1stSet_1000m, nlcd2021_1000m)
biom_pred_1000m

identical(names(biom_1000m), names(biom_pred_1000m))
stopifnot(identical(names(biom_1000m), names(biom_pred_1000m)))

if(FALSE) {
  par(mfrow = c(4,4))
  i <- 15
  for (i in 1:nlyr(biom_1000m)) {
    plot(biom_1000m[[i]], main = names(biom_1000m)[i])
    print(minmax(biom_1000m[[i]]))
    summary(biom_1000m[[i]])
  }

  par(mfrow = c(4,4))
  for (i in 1:nlyr(biom_pred_1000m)) {
    plot(biom_pred_1000m[[i]], main = names(biom_pred_1000m)[i])
    print(minmax(biom_pred_1000m[[i]]))
    summary(biom_pred_1000m[[i]])
  }
}

usshp_transformed <- terra::project(usshp, crs(biom_1000m))
# Add 1 km buffer so that when I clip raster, I do not lose some edge pixels
usshp_transformed <- terra::buffer(usshp_transformed, width = 1000)

if(FALSE) {
  par(mfrow = c(2,2))
  plot(biom_1000m[[1]], main = names(biom_1000m)[1])
  plot(usshp_transformed, add=TRUE)
}



# objects and function for model fitting
# ----------------------------------------------

# order failed gam for Pseudemys rubriventris and Cassida piperata,
# stream_Ndist failed gam for Cassida piperata but not for Pseudemys rubriventris,
# also nlcd_barren failed gam for Cassida piperata

# get sdm data (extract vars at points)
# pseudo random points generated at 2 times the number of occurrences (Liu et al., 2013)

# list of models to be used
# model_list <- c("rf","brt","gam","maxent")
model_list <- c("rf","brt","maxent")
model_list <- c("rf","brt")
model_replication <- c("sub","boot")
model_iter <- 5 # should be 10 ideally

# List of seeds for different background draws
seeds <- c(42, 123, 789, 299, 1729, 456, 101, 567, 890, 345)
seeds <- c(42, 123, 789, 299, 1729)
seeds <- c(42, 123)

model_ncores <- 30

# how many times background records are drawn compared to presences
bgfold1000 <- 4  # 4X for 1km
bgfold100_30 <- 2 #2X for 100m and 30m


# Create a function to train the models with different background points
train_sdm_with_different_bg <- function(seed, sp_res, biom_res_aoi, model_list, replication, bgfold, non_na_mask, ncores, iter) {
  set.seed(seed)

  # Generate a new set of background points
  d_res <- sdm::sdmData(
    presabs ~ .,
    train = sp_res,
    predictors = biom_res_aoi,
    bg = list(n = bgfold * nrow(sp_res), method = "gRandom", exclude = TRUE, mask = non_na_mask),
    impute = TRUE
  )
  # exclude argument excludes sampling background only from presence locations.
  # even without mask argument, the algorithm samples bg only from non-NA pixels, but adding it does not hurt

  # Train models with the new set of background points
  m_res <- sdm(
    presabs ~ .,
    data = d_res,
    methods = model_list,
    replication = replication,
    parallelSetting = list(ncore = ncores, method = "parallel"),
    test.pct = 0.3,
    n = iter
  )

  return(m_res)
}





# ------------------------- Species list ----------------------
# -------------------------------------------------------------

species_occ_folder <- file.path(root_path, "Occurrences_processed")
species_vector <- list.files(species_occ_folder)
species_vector

spcount <- 40

for(spcount in 1:10) { # ========= begin species loop


  keep_objects <- c("root_path", "usshp",
                    "biom_1000m", "biom_pred_1000m",
                    "usshp_transformed", "splist", "spcount", "species_vector", "species_occ_folder",
                    "train_sdm_with_different_bg", "bgfold1000", "bgfold100_30",
                    "model_list", "model_replication", "model_iter", "seeds", "model_ncores")

  # Remove all objects except the ones you want to keep
  rm(list = setdiff(ls(), keep_objects))
  print(ls())


  myspecies <- species_vector[spcount]; print(myspecies)

  sp.outputdir <- file.path(root_path, "SDM_EESC", myspecies); sp.outputdir
  dir.create(sp.outputdir)
  dir.create(file.path(sp.outputdir, "raster_output"))
  dir.create(file.path(sp.outputdir, "vector_output"))
  dir.create(file.path(sp.outputdir, "model"))

  spdatapath <- file.path(species_occ_folder, myspecies); spdatapath

  # species background
  # ------------------
  # rm(sp.background, sp.background_transformed)
  sp.background <- vect(paste0(spdatapath, "/background/background.shp")); sp.background
  crs(sp.background) <- "EPSG:4326"
  Sys.setenv(PROJ_NETWORK = "OFF")
  print(crs(biom_1000m))

  sp.background_transformed <- terra::project(sp.background, crs(biom_1000m))
  rm(sp.background)
  sp.background <- sp.background_transformed
  plot(biom_1000m[[1]], main = names(biom_1000m)[1])
  plot(sp.background, border='black', add=TRUE)

  # when I analyzed 15 species, I found a few species with suitable binary raster having suitable sites right at the border of the background
  # add another 250km to this background which will serve as model training area
  sp.background_bf <- terra::buffer(sp.background, width = 250*1000)
  plot(sp.background_bf, border='black', add=TRUE)
  sp.background_bf <- terra::intersect(sp.background_bf, usshp_transformed)
  plot(sp.background_bf, border='red', add=TRUE)


  # species occurrences
  # -------------------
  occurrence_folder <- file.path(spdatapath, "occurrences_finalized")
  occ_files <- list.files(occurrence_folder, pattern = '.gpkg$')

  points_list <- list()

  # Loop through each file and read the shapefile
  for (file in occ_files) {
    points <- st_read(file.path(occurrence_folder, file))
    points_list <- append(points_list, list(points))
  }
  combined_points <- do.call(rbind, points_list)
  print(combined_points)

  combined_points_transformed <- st_transform(combined_points, st_crs(biom_1000m))
  points(combined_points_transformed)





  # Add a column called prsabs with a value of 1 for all points
  combined_points_transformed$presabs <- 1
  sp <- vect(combined_points_transformed); sp
  # crop occurrences outside of individually determined MCP (e.g., 95% MCP)
  sp_1000m <- crop(sp, sp.background)



  # ------------------------------------------------------------------
  # ------------------- modeling at 1km resolution -------------------
  # ==================================================================

  sp_1000m <- sp_1000m[sp_1000m$positional_accuracy_meters <= 500, ]
  points(sp_1000m, col='orange')





  # this section was moved from up because I have to sample 5000 points only after clipping to the bounday and removing points with high uncertainty
  if(nrow(sp_1000m) > 5000) {
    # Randomly sample 5000 features
    sp_1000m <- sp_1000m[sample(1:nrow(sp_1000m), 5000), ]

    points(sp_1000m, col='red')
  }

  sp_1000m_count <- nrow(sp_1000m)






  # crop lowest resolution covariates to area of interest (aoi)
  biom_1000m_aoi <- crop(biom_1000m, sp.background, mask=T, overwrite = TRUE)
  biom_1000m_aoi

  # correlation analysis on vars in aoi
  vif_biom_1000m_aoi <- vifcor(biom_1000m_aoi, th=0.7)
  vif_biom_1000m_aoi

  # exclude correlated variables in model training data
  biom_1000m_aoi_0.7 <- exclude(biom_1000m_aoi, vif_biom_1000m_aoi)
  names(biom_1000m_aoi_0.7)
  nlyr(biom_1000m_aoi_0.7)
  if(FALSE) {
    plot(biom_1000m_aoi_0.7)
  }

  # compute non-NA mask
  non_na_mask_1000m <- !is.na(biom_1000m_aoi_0.7[[1]])
  if(FALSE) {
    plot(non_na_mask_1000m)
  }

  # exclude correlated variables in prediction data
  biom_pred_1000m_aoi <- crop(biom_pred_1000m, sp.background_bf, mask=T, overwrite = TRUE)
  biom_pred_1000m_aoi

  if(FALSE) {
    plot(biom_pred_1000m_aoi[[1]])
    plot(sp.background, add=T)
  }

  biom_pred_1000m_aoi_0.7 <- exclude(biom_pred_1000m_aoi, vif_biom_1000m_aoi)
  names(biom_pred_1000m_aoi_0.7)
  nlyr(biom_pred_1000m_aoi_0.7)

  if(FALSE) {
    plot(biom_pred_1000m_aoi_0.7)
  }

  # plot all covariates and prediction variables side by side, overlaying with points and background boundary
  if(FALSE) {
    par(mfrow=c(2,2))
    for (i in 1:nlyr(biom_1000m_aoi_0.7)) {
      plot(biom_1000m_aoi_0.7[[i]], main = paste0(names(biom_1000m_aoi_0.7)[i], ", 1km precision pts, background") )
      points(sp_1000m, col='black', pch=1)
      plot(sp.background, add=T, border = 'blue')

      plot(biom_pred_1000m_aoi_0.7[[i]], main = paste0(names(biom_pred_1000m_aoi_0.7)[i], " Pred, 1km precision pts, bck") )
      points(sp_1000m, col='black', pch=1)
      plot(sp.background, add=T, border = 'blue')

      print(cbind(minmax(biom_1000m_aoi_0.7[[i]]), minmax(biom_pred_1000m_aoi_0.7[[i]])))
      summary(biom_1000m_aoi_0.7[[i]])
    }
  }


  pdf(file.path(sp.outputdir, "all covariates in AOI with points and boundary - 1000m.pdf"), width = 8, height = 8)
    par(mfrow = c(2, 2))
    for (i in 1:nlyr(biom_1000m_aoi_0.7)) {
      plot(biom_1000m_aoi_0.7[[i]], main = paste0(names(biom_1000m_aoi_0.7)[i], ", 1000m, occur, train_area"))
      points(sp_1000m, col = 'black', pch = 1)
      plot(sp.background, add = TRUE, border = 'blue')

      plot(biom_pred_1000m_aoi_0.7[[i]], main = paste0(names(biom_pred_1000m_aoi_0.7)[i], " pred, 1000m, pred_area"))
      points(sp_1000m, col = 'black', pch = 1)
      plot(sp.background, add = TRUE, border = 'blue')
    }
  dev.off()


  pdf(file.path(sp.outputdir, "all covariates in AOI - 1000m.pdf"), width = 8, height = 8)  # Adjust width and height as needed
    par(mfrow = c(2, 2))
    for (i in 1:nlyr(biom_1000m_aoi_0.7)) {
      plot(biom_1000m_aoi_0.7[[i]], main = paste0(names(biom_1000m_aoi_0.7)[i], ", 1000m, train_area"))
      plot(sp.background, add = TRUE, border = 'blue')

      plot(biom_pred_1000m_aoi_0.7[[i]], main = paste0(names(biom_pred_1000m_aoi_0.7)[i], " pred, 1000m, pred_area"))
      plot(sp.background, add = TRUE, border = 'blue')
    }
  dev.off()


  # Initialize an empty list to store model objects
  m_1000m_list <- list()

  # Loop through seeds, train models, and store them
  for (s in seeds) {
    model <- train_sdm_with_different_bg(
      seed = s,
      sp_res = sp_1000m,
      biom_res_aoi = biom_1000m_aoi_0.7,
      model_list = model_list,
      replication = model_replication,
      bgfold = bgfold1000,
      non_na_mask = non_na_mask_1000m,
      ncores = model_ncores,
      iter = model_iter
    )

    m_1000m_list[[length(m_1000m_list) + 1]] <- model
  }

  # gui(m_1000m_list[[1]])
  m_1000m_list
  getVarImp(m_1000m_list[[1]])

  # write the model summary to the file
  writeLines(capture.output(show(m_1000m_list)), con = file.path(sp.outputdir, "model_1000m_summary.txt"))

  # since the sdm data was not saved by the main model building function, lets create one for visualization purpose
  set.seed(seeds[1])
  d_1000m <- sdm::sdmData(
    presabs ~ .,
    train = sp_1000m,
    predictors = biom_1000m_aoi_0.7,
    bg = list(n = bgfold1000 * nrow(sp_1000m), method = "gRandom", exclude = TRUE, mask = non_na_mask_1000m),
    impute = TRUE
  )
  df_1000m <- as.data.frame(d_1000m); head(df_1000m)
  sum(is.na(df_1000m))
  df_1000m <- data.frame(species = df_1000m$presabs, d_1000m@info@coords[,2:3]); head(df_1000m)
  summary(df_1000m)
  xy_1000m <- as.matrix(df_1000m[,c("x","y")])
  coordinates(df_1000m) <- c("x","y")
  crs(df_1000m) <- crs(sp.background)
  head(df_1000m)
  table(df_1000m$species)


  # variable importance for all models based on AUC and COR
  vip_cor_1000m_allbg <- data.frame()
  for (i in seq_along(m_1000m_list)) {
    vip <- getVarImp(m_1000m_list[[i]])
    vip_cor <- as.data.frame(vip@varImportanceMean$corTest)
    vip_cor$bck_iteration <- i
    vip_cor_1000m_allbg <- rbind(vip_cor_1000m_allbg, vip_cor)
  }
  write.csv(vip_cor_1000m_allbg, file.path(sp.outputdir, "variable_importance_cor_allBck_1000m.csv"), row.names = FALSE)

  vip_cor_1000m_allbg <- vip_cor_1000m_allbg[, c("variables", "corTest")]
  vip_cor_1000m_avg <- aggregate(corTest ~ variables, data = vip_cor_1000m_allbg, FUN = mean)
  vip_cor_1000m_avg <- vip_cor_1000m_avg[order(-vip_cor_1000m_avg$corTest),]
  write.csv(vip_cor_1000m_avg, file.path(sp.outputdir, "variable_importance_cor_1000m.csv"), row.names = FALSE)


  vip_auc_1000m_allbg <- data.frame()
  for (i in seq_along(m_1000m_list)) {
    vip <- getVarImp(m_1000m_list[[i]])
    vip_auc <- as.data.frame(vip@varImportanceMean$AUCtest)
    vip_auc$bck_iteration <- i
    vip_auc_1000m_allbg <- rbind(vip_auc_1000m_allbg, vip_auc)
  }
  write.csv(vip_auc_1000m_allbg, file.path(sp.outputdir, "variable_importance_auc_allBck_1000m.csv"), row.names = FALSE)

  vip_auc_1000m_allbg <- vip_auc_1000m_allbg[, c("variables", "AUCtest")]
  vip_auc_1000m_avg <- aggregate(AUCtest ~ variables, data = vip_auc_1000m_allbg, FUN = mean)
  vip_auc_1000m_avg <- vip_auc_1000m_avg[order(-vip_auc_1000m_avg$AUCtest),]
  write.csv(vip_auc_1000m_avg, file.path(sp.outputdir, "variable_importance_auc_1000m.csv"), row.names = FALSE)

  # plot of general importance of variables
  if(FALSE) {
    par(mfrow=c(1,2))
    barplot(vip_auc_1000m_avg$AUCtest ~ vip_auc_1000m_avg$variables, main = "Variable Imortance (AUC based)",xlab = "",ylab="",las=2,cex.names=0.5)
    barplot(vip_cor_1000m_avg$corTest ~ vip_cor_1000m_avg$variables, main = "Variable Imortance (correlation based)",xlab = "",ylab="",las=2,cex.names=0.5)
  }

  pdf(file.path(sp.outputdir, "variable importance - 1000m.pdf"), width = 8, height = 4)
    par(mfrow=c(1,2), cex = 0.5, mar = c(8, 4, 2, 1) + 0.1)
    barplot(vip_auc_1000m_avg$AUCtest ~ vip_auc_1000m_avg$variables, main = "Variable Imortance (AUC based)",
            xlab = "", ylab="", las=2, cex.names=0.75, col = "skyblue", border = NA )
    barplot(vip_cor_1000m_avg$corTest ~ vip_cor_1000m_avg$variables, main = "Variable Imortance (correlation based)",
            xlab = "", ylab="", las=2, cex.names=0.75, col = "skyblue", border = NA )
  dev.off()


  # plot presence and absence points from df_1000m
  mostimpvar <- vip_auc_1000m_avg$variables[vip_auc_1000m_avg$AUCtest == max(vip_auc_1000m_avg$AUCtest)]
  title <- paste0("Prs (", length(df_1000m[df_1000m$species == 1, ]), ", red) & bck (", length(df_1000m[df_1000m$species == 0, ]), ", white) points; most imp var (", mostimpvar, ")", "\nmodel training (black line) & pred area (red line)")
  plot(biom_pred_1000m_aoi_0.7[[mostimpvar]], main=title)
  plot(sp.background, add=T)
  plot(sp.background_bf, add=T, border="red", lwd=2)
  points(df_1000m[df_1000m$species == 0, ], col="white", pch=1) # pseudoabsence points
  points(df_1000m[df_1000m$species == 1, ], col="red", pch=1)  # presence points


  par(mar = c(4, 4, 10, 2))
  jpeg(file.path(sp.outputdir, "presence and pseudoabsence points on most important variable - 1000m.jpg"), width = 8, height = 9, res = 300, units = 'in')
    plot(biom_pred_1000m_aoi_0.7[[mostimpvar]], main=title)
    plot(sp.background, add=T)
    plot(sp.background_bf, add=T, border="red", lwd=2)
    points(df_1000m[df_1000m$species == 0, ], col="white", pch=1) # pseudoabsence points
    points(df_1000m[df_1000m$species == 1, ], col="red", pch=1)  # presence points
  dev.off()


  #  -------------- predict now ------------

  # Initialize a list to store predictions for each model
  pred_1000m_list <- vector("list", length(m_1000m_list))

  # Loop through the models stored in m_1000m_list and generate predictions
  for (i in seq_along(m_1000m_list)) {

    # Access the i-th model in the list
    model <- m_1000m_list[[i]]

    # Generate a unique filename for each prediction, based on the model index
    temp_filename <- tempfile(pattern = paste0("pred_temp_seed_", i), fileext = ".tif")
    final_filename <- file.path(sp.outputdir, paste0("raster_output/preds_1000m_seed_", i, ".tif"))

    # Perform the prediction for this model
    pred_1000m <- predict(
      object = model,                            # The trained model
      newdata = biom_pred_1000m_aoi_0.7,       # Prediction data
      filename = temp_filename,                  # Use a unique temp file for each prediction
      parallelSetting = list(ncore = model_ncores), # Parallel settings
      overwrite = TRUE                           # Overwrite existing temp file if necessary
    )


    names(pred_1000m)
    rm(modified_names)
    modified_names <- gsub("_sp_presabs__", "", names(pred_1000m))
    modified_names <- paste0("bg_", i, "_", modified_names)
    names(pred_1000m) <- modified_names

    # Move the temp file to the final desired location - this did not change the layer names though
    file.copy(temp_filename, final_filename)

    # Store the prediction in the list
    pred_1000m_list[[i]] <- pred_1000m
    rm(pred_1000m)

    # Optionally print or store prediction results
    print(paste("Prediction completed for model", i, "and saved to:", final_filename))
  }

  pred_1000m_stacked <- rast(pred_1000m_list)
  # rm(stacked_filename)
  # stacked_filename <- file.path(sp.outputdir, "raster_output/preds_1000m_STACKED.tif")
  # writeRaster(pred_1000m_stacked, filename = stacked_filename, overwrite = TRUE)

  # print(paste("All predictions stacked and saved to:", stacked_filename))


  if(FALSE) {
    par(mfrow=c(4,4))
    for (i in 1:nlyr(pred_1000m_stacked)) {
      plot(pred_1000m_stacked[[i]], main = names(pred_1000m_stacked)[i])
    }
  }

  print(pred_1000m_stacked[[1]])
  plot(pred_1000m_stacked[[1]])

  # get general model predictions for min, max, and sd
  pred_1000m_min <- min(pred_1000m_stacked, na.rm = TRUE)
  pred_1000m_max <- max(pred_1000m_stacked, na.rm = TRUE)
  pred_1000m_sd <- stdev(pred_1000m_stacked, na.rm = TRUE)


  # ensemble prediction now
  # -------------------------
  # get evaluation metrics for each model along with a column of information about model, run, etc
  ev_1000m <- data.frame()

  for (i in seq_along(m_1000m_list)) {
    temp <- getEvaluation(m_1000m_list[[i]], stat = c("sensitivity", "specificity", "TSS", "Kappa", "AUC", "threshold"), opt = 2)
    model_info <- getModelInfo(m_1000m_list[[i]])
    model_layers <- paste0("bg_", i, "_id_", model_info$modelID, "_m_", model_info$method, "_", model_info$replication, "_rep_", model_info$replicationID)
    temp$layer_name <- model_layers
    ev_1000m <- rbind(ev_1000m, temp)
  }

  # this evaluation metric dataframe carries information of every single model fitted. Some models fail to predict for whatever reason.
  # So, to use this later for weighted raster, subset this to match the layer names in prediction raster list

  # create a pattern by removing "_re_" and everything after it, so we can match the prefix
  rm(pattern_stack, matching_indices)
  pattern_stack <- gsub("__re_.*", "", names(pred_1000m_stacked))

  matching_vector <- rep(FALSE, nrow(ev_1000m))
  for (pattern in pattern_stack) {
    matching_vector <- matching_vector | sapply(ev_1000m$layer_name, function(x) grepl(pattern, x))
  }
  ev_1000m <- ev_1000m[matching_vector, ]
  stopifnot(nrow(ev_1000m) == nlyr(pred_1000m_stacked))


  # threshold based on weighted average threshold for all models
  thres_1000m <- weighted.mean(ev_1000m$threshold, ev_1000m$sensitivity + ev_1000m$specificity)

  en_1000m <- app(pred_1000m_stacked, fun = function(x) {
    terra::weighted.mean(x, w = (ev_1000m$sensitivity + ev_1000m$specificity), na.rm = TRUE)
  })
  print(en_1000m)

  # visualize model outputs and areas of agreement
  if(FALSE) {
    par(mfrow=c(2,2))
    plot(pred_1000m_min, main = "Min")
    plot(pred_1000m_max, main = "Max")
    plot(pred_1000m_sd, main = "StDev")
    plot(en_1000m, main = "Ensemble")
    points(sp_1000m, col='red', pch=1)
  }


  # get presence/absence raster map, all cells with POC greater than threshold = 1 for presence
  pa_1000m <- ifel(en_1000m >= thres_1000m, 1, NA)

  if(FALSE) {
    plot(pa_1000m, col='yellow', colNA='black')
    plot(sp.background, add=T, border="purple")
    plot(sp.background_bf, add=T, border="white")
    points(sp_1000m,col='blue', pch=1)
  }


  # Adjust the origin to align with the grid properly with the lower-left corner of your extent
  # without this adjustment, the polygon can have (and, had) a substantial discrepancy with the raster
  # because the origin was not a multiple of the raster resolution
  new_origin_x <- xmin(pa_1000m) - (xmin(pa_1000m) %% 1000)  # Align to nearest 1000m grid
  new_origin_y <- ymin(pa_1000m) - (ymin(pa_1000m) %% 1000)
  origin(pa_1000m) <- c(new_origin_x, new_origin_y)

  # turn p/a raster into polygon
  pa_1000m_poly <- as.polygons(pa_1000m)

  # plot(pa_1000m, col='red', xlim=c(1520000,1550000), ylim=c(2320000,2350000))
  # plot(pa_1000m_poly, add=TRUE)


  # save plots
  # --------------------
  pdf(file.path(sp.outputdir, "predictions of each model - 1000m.pdf"), width = 16, height = 16)
    par(mfrow = c(4, 4))
    for (i in 1:nlyr(pred_1000m_stacked)) {
      plot(pred_1000m_stacked[[i]], main = names(pred_1000m_stacked)[i])
    }
  dev.off()


  pdf(file.path(sp.outputdir, "min, max, sd and ensemble of all models - 1000m.pdf"), width = 16, height = 16)
    par(mfrow=c(2,2))
    plot(pred_1000m_min,main = "Min")
    plot(pred_1000m_max,main = "Max")
    plot(pred_1000m_sd,main = "StDev")
    plot(en_1000m,main = "Ensemble")
  dev.off()

  jpeg(file.path(sp.outputdir, "ensemble of all models - 1000m.jpg"), width = 8, height = 8, res = 300, units = 'in')
    plot(en_1000m,main = "Ensemble")
  dev.off()

  jpeg(file.path(sp.outputdir, "ensemble of all models - 1000m wPoints.jpg"), width = 8, height = 8, res = 300, units = 'in')
    plot(en_1000m,main = "Ensemble")
    points(sp_1000m,col='red', pch=1)
  dev.off()

  jpeg(file.path(sp.outputdir, "suitable binary habitat - 1000m.jpg"), width = 8, height = 8, res = 300, units = 'in')
    plot(pa_1000m, col='yellow', colNA='black', main="Suitable binary habitat")
    plot(sp.background, add=T, border="purple")
  dev.off()


  jpeg(file.path(sp.outputdir, "suitable binary habitat - 1000m wPoints.jpg"), width = 8, height = 8, res = 300, units = 'in')
    plot(pa_1000m, col='yellow', colNA='black', main="Suitable binary habitat")
    plot(sp.background, add=T, border="purple")
    points(sp_1000m,col='blue', pch=1)
  dev.off()


  if(FALSE) {
    plot(pa_1000m, col='red')
    plot(sp.background,add=T)
    points(sp_1000m,col='blue', pch=1)
  }


  # Save the SpatRaster object
  writeRaster(pa_1000m, file.path(sp.outputdir, "raster_output/pa_1000m_suitable_raster.tif"), overwrite = TRUE)
  writeRaster(en_1000m, file.path(sp.outputdir, "raster_output/ensemble_1000m.tif"), overwrite = TRUE)

  # Save the SpatVector objects
  writeVector(sp.background, file.path(sp.outputdir, "vector_output/sdm_background.shp"), overwrite = TRUE)
  writeVector(sp_1000m, file.path(sp.outputdir, "vector_output/sp_1000m_occurrences.shp"), overwrite = TRUE)
  writeVector(pa_1000m_poly, file.path(sp.outputdir, "vector_output/pa_1000m_suitable_polygon.shp"), overwrite = TRUE)

  # Save the sdm model object to a file
  saveRDS(m_1000m_list, file = file.path(sp.outputdir, "model/model_1000m.rds"))


  # model data summary save
  # ----------------------------

  # 1km
  d1 <- data.frame(resolution = "1000m", variable = "presence_pts", value = length(df_1000m[df_1000m$species == 1, ])); d1
  d2 <- data.frame(resolution = "1000m", variable = "pseudoabsence_pts", value = length(df_1000m[df_1000m$species == 0, ])); d2

  rm(non_na_count, cell_area_m2, non_na_area_km2)
  non_na_count <- global(pa_1000m, fun = "notNA", na.rm = TRUE)[, 1] # number of non-NA cells
  cell_area_m2 <- res(pa_1000m)[1] * res(pa_1000m)[2]  # area of one cell in square meters
  non_na_area_km2 <- non_na_count * cell_area_m2 / 1e6
  d3 <- data.frame(resolution = "1000m", variable = "suitable_area_km2", value = non_na_area_km2); d3

  d4 <- data.frame(resolution = "1000m", variable = "training_area_km2", value = round(expanse(sp.background, unit = "km"))); d4
  d4a <- data.frame(resolution = "1000m", variable = "binary_threshold", value = thres_1000m); d4a

  # rbind all
  model_data_summary <- rbind(d1, d2, d3, d4, d4a); model_data_summary
  write.csv(model_data_summary, file.path(sp.outputdir, "model_1000m_data_summary.csv"), row.names = FALSE)


} # ========= close species loop
